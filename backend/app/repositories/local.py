import json
from pathlib import Path
from threading import RLock
from uuid import uuid4

from fastapi import HTTPException

from app.providers.mock_asr import PROVIDERS, MockASRProvider
from app.schemas.models import Project, ProjectInput, SegmentEdit, now
from app.security.permissions import check_revision, project_access


class LocalRepository:
    """개발 전용 단일 프로세스 JSON 저장소. Firestore 대체 운영 DB가 아니다."""

    def __init__(self, directory: Path):
        self.path = directory / "mock-data.json"
        self.lock = RLock()

    def read(self):
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            data.setdefault("users", {})
            return data
        return {"projects": [], "transcripts": {}, "users": {}}

    def write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def list_projects(self, uid, archived=False):
        with self.lock:
            return [Project.model_validate(p).model_dump() for p in reversed(self.read()["projects"])
                    if (p["owner_uid"] == uid or uid in p.get("collaborator_uids", [])) and p.get("archived", False) == archived]

    def create_project(self, uid: str, payload: ProjectInput):
        with self.lock:
            data = self.read()
            project = Project(id=str(uuid4()), owner_uid=uid, created_at=now(), updated_at=now(), **payload.model_dump()).model_dump()
            data["projects"].append(project)
            self.write(data)
            return project

    def get_project(self, uid, project_id):
        with self.lock:
            project = next((p for p in self.read()["projects"] if p["id"] == project_id), None)
            return Project.model_validate(project_access(project, uid)).model_dump()

    def ensure_user(self, claims, initial_role="pending"):
        with self.lock:
            data = self.read()
            uid = claims["uid"]
            if uid not in data["users"]:
                data["users"][uid] = {"uid": uid, "display_name": claims.get("name") or "연구자", "email": claims.get("email", "").casefold(), "role": initial_role, "approved": initial_role != "pending", "created_at": now()}
                self.write(data)
            return data["users"][uid]

    def list_users(self, offset=0, limit=20):
        with self.lock:
            return list(self.read()["users"].values())[offset:offset+limit]

    def approve_user(self, actor_uid, uid, role):
        with self.lock:
            data = self.read()
            actor = data["users"].get(actor_uid, {})
            target = data["users"].get(uid)
            if actor.get("role") != "admin" or not actor.get("approved"):
                raise HTTPException(403, "관리자 권한이 필요합니다.")
            if not target:
                raise HTTPException(404, "사용자를 찾을 수 없습니다.")
            if target.get("role") == "admin":
                raise HTTPException(403, "관리자 계정은 이 화면에서 변경할 수 없습니다.")
            target.update(role=role, approved=role != "pending")
            self.write(data)
            return target

    def mutate(self, uid, project_id, revision, changes):
        with self.lock:
            data = self.read()
            project = next((p for p in data["projects"] if p["id"] == project_id), None)
            project_access(project, uid, owner_only=True)
            check_revision(project, revision)
            project.update(**changes, revision=revision + 1, updated_at=now())
            self.write(data)
            return Project.model_validate(project).model_dump()

    def find_user(self, email):
        with self.lock:
            return next((u for u in self.read()["users"].values() if u["email"] == email.casefold()), None)

    def members(self, project):
        with self.lock:
            users = self.read()["users"]
            return [users[uid] for uid in [project["owner_uid"], *project.get("collaborator_uids", [])] if uid in users]

    async def transcript(self, uid):
        # 샘플 생성만 비동기이며 원본 ASR fixture와 수정 세그먼트는 분리한다.
        runs = [await MockASRProvider(p).transcribe() for p in PROVIDERS]
        with self.lock:
            data = self.read()
            if uid not in data["transcripts"]:
                segments = []
                for i, segment in enumerate(runs[0].segments):
                    candidates = [{"provider": run.provider, "text": run.segments[i].text} for run in runs]
                    disagreed = len({c["text"] for c in candidates}) > 1
                    segments.append({
                        "id": segment.id, "start_ms": segment.start_ms, "end_ms": segment.end_ms,
                        "speaker": f"화자 {i % 3 + 1}", "original_text": segment.text, "text": segment.text,
                        "candidates": candidates, "agreement": "DISAGREEMENT" if disagreed else "AGREED",
                        "status": "NEEDS_REVIEW", "revision": 1, "reviewed_by": None,
                        "reasons": ["ASR_DISAGREEMENT"] if disagreed else [],
                    })
                data["transcripts"][uid] = {"id": "demo", "mode": "mock", "title": "자유 낙하에 대한 소집단 토의", "segments": segments, "raw_runs": [r.model_dump() for r in runs], "edits": []}
                self.write(data)
            return data["transcripts"][uid]

    def edit(self, uid: str, segment_id: str, payload: SegmentEdit):
        with self.lock:
            data = self.read()
            transcript = data["transcripts"].get(uid)
            segment = next((s for s in (transcript or {}).get("segments", []) if s["id"] == segment_id), None)
            if segment is None:
                raise HTTPException(404, "발화를 찾을 수 없습니다.")
            if segment["revision"] != payload.revision:
                raise HTTPException(409, "다른 창에서 수정되었습니다. 새로고침 후 다시 확인하세요.")
            transcript["edits"].append({"id": str(uuid4()), "segment_id": segment_id, "editor_uid": uid, "created_at": now(), "before": dict(segment), "after": payload.model_dump()})
            segment.update(text=payload.text, speaker=payload.speaker, status=payload.status,
                           revision=segment["revision"] + 1,
                           reviewed_by=uid if payload.status == "REVIEWED" else None)
            self.write(data)
            return segment
