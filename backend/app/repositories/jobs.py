from fastapi import HTTPException
from firebase_admin import firestore

from app.schemas.models import now


class JobRepository:
    """모드별 기존 저장소를 사용하며 jobs는 프로젝트 하위 서버 전용 문서다."""

    def __init__(self, repo):
        self.repo = repo

    def collection(self, project_id):
        return self.repo.db.collection("projects").document(project_id).collection("jobs")

    def get(self, project_id, job_id):
        if hasattr(self.repo, "db"):
            item = self.collection(project_id).document(job_id).get().to_dict()
        else:
            with self.repo.lock:
                item = self.repo.read().get("jobs", {}).get(project_id, {}).get(job_id)
        if not item:
            raise HTTPException(404, "작업을 찾을 수 없습니다.")
        return dict(item)

    def list(self, project_id):
        if hasattr(self.repo, "db"):
            return [d.to_dict() for d in self.collection(project_id).order_by("created_at", direction=firestore.Query.DESCENDING).limit(50).stream()]
        with self.repo.lock:
            items = self.repo.read().get("jobs", {}).get(project_id, {}).values()
            return sorted(items, key=lambda j: j["created_at"], reverse=True)[:50]

    def create(self, item):
        if hasattr(self.repo, "db"):
            ref = self.collection(item["project_id"]).document(item["id"])

            @firestore.transactional
            def insert(transaction):
                old = ref.get(transaction=transaction).to_dict()
                if old is not None:
                    return old
                transaction.create(ref, item)
                return item

            return insert(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            jobs = data.setdefault("jobs", {}).setdefault(item["project_id"], {})
            result = jobs.setdefault(item["id"], item)
            self.repo.write(data)
            return dict(result)

    def update(self, job, **changes):
        def changed(current):
            if current is None:
                raise HTTPException(404, "작업을 찾을 수 없습니다.")
            if current["revision"] != job["revision"]:
                raise HTTPException(409, "작업이 변경되었습니다. 새로고침하세요.")
            return {**current, **changes, "revision": current["revision"] + 1, "updated_at": now()}

        if hasattr(self.repo, "db"):
            ref = self.collection(job["project_id"]).document(job["id"])

            @firestore.transactional
            def update(transaction):
                result = changed(ref.get(transaction=transaction).to_dict())
                transaction.update(ref, result)
                return result

            return update(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            jobs = data.setdefault("jobs", {}).setdefault(job["project_id"], {})
            jobs[job["id"]] = changed(jobs.get(job["id"]))
            self.repo.write(data)
            return dict(jobs[job["id"]])
