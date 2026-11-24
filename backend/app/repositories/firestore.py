from uuid import uuid4

from fastapi import HTTPException
from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter, Or

from app.schemas.models import Project, now
from app.security.permissions import check_revision, project_access


class FirestoreRepository:
    """Admin SDK는 Rules를 우회하므로 모든 프로젝트 접근을 서버에서 재검사한다."""

    def __init__(self, client):
        self.db = client

    def ensure_user(self, claims, initial_role="pending"):
        ref = self.db.collection("users").document(claims["uid"])

        @firestore.transactional
        def ensure(transaction):
            snapshot = ref.get(transaction=transaction)
            profile = snapshot.to_dict()
            if profile is None:
                profile = {"uid": claims["uid"], "display_name": claims.get("name") or "연구자", "email": claims.get("email", "").casefold(), "role": initial_role, "approved": initial_role != "pending", "created_at": now()}
                transaction.create(ref, profile)
            else:
                # 승인/역할은 유지하고 검증된 Google 프로필 변경만 동기화한다.
                current = {"email": claims.get("email", "").casefold(), "display_name": claims.get("name") or "연구자"}
                changed = {key: value for key, value in current.items() if profile.get(key) != value}
                if changed:
                    profile.update(changed)
                    transaction.update(ref, changed)
            return profile

        return ensure(self.db.transaction())

    def list_users(self, offset=0, limit=20):
        return [doc.to_dict() for doc in self.db.collection("users").order_by("created_at").offset(offset).limit(limit).stream()]

    def approve_user(self, actor_uid, uid, role):
        actor_ref = self.db.collection("users").document(actor_uid)
        target_ref = self.db.collection("users").document(uid)

        @firestore.transactional
        def approve(transaction):
            actor = actor_ref.get(transaction=transaction).to_dict() or {}
            target = target_ref.get(transaction=transaction).to_dict()
            if actor.get("role") != "admin" or not actor.get("approved"):
                raise HTTPException(403, "관리자 권한이 필요합니다.")
            if not target:
                raise HTTPException(404, "사용자를 찾을 수 없습니다.")
            if target.get("role") == "admin":
                raise HTTPException(403, "관리자 계정은 이 화면에서 변경할 수 없습니다.")
            target.update(role=role, approved=role != "pending")
            transaction.update(target_ref, {"role": role, "approved": role != "pending"})
            return target

        return approve(self.db.transaction())

    def list_projects(self, uid, archived=False):
        query = self.db.collection("projects").where(filter=Or([
            FieldFilter("owner_uid", "==", uid), FieldFilter("collaborator_uids", "array_contains", uid)
        ]))
        items = [Project.model_validate(doc.to_dict()).model_dump() for doc in query.stream()]
        return sorted([p for p in items if p["archived"] == archived], key=lambda p: p["created_at"], reverse=True)

    def create_project(self, uid, payload):
        project = Project(id=str(uuid4()), owner_uid=uid, created_at=now(), updated_at=now(), **payload.model_dump()).model_dump()
        self.db.collection("projects").document(project["id"]).create(project)
        return project

    def get_project(self, uid, project_id):
        project = self.db.collection("projects").document(project_id).get().to_dict()
        return Project.model_validate(project_access(project, uid)).model_dump()

    def mutate(self, uid, project_id, revision, changes):
        ref = self.db.collection("projects").document(project_id)

        @firestore.transactional
        def update(transaction):
            project = ref.get(transaction=transaction).to_dict()
            project_access(project, uid, owner_only=True)
            check_revision(project, revision)
            project.update(**changes, revision=revision + 1, updated_at=now())
            transaction.update(ref, project)
            return Project.model_validate(project).model_dump()

        return update(self.db.transaction())

    def find_user(self, email):
        users = list(self.db.collection("users").where(filter=FieldFilter("email", "==", email.casefold())).limit(1).stream())
        return users[0].to_dict() if users else None

    def members(self, project):
        uids = [project["owner_uid"], *project.get("collaborator_uids", [])]
        refs = [self.db.collection("users").document(uid) for uid in uids]
        return [doc.to_dict() for doc in self.db.get_all(refs) if doc.exists]
