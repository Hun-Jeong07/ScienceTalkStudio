from copy import deepcopy

from fastapi import HTTPException
from firebase_admin import firestore

from app.schemas.models import now


class RunRepository:
    def __init__(self, repo):
        self.repo = repo

    def collection(self, project_id, job_id):
        return self.repo.db.collection("projects").document(project_id).collection("jobs").document(job_id).collection("runs")

    def local_records(self, data, project_id, job_id):
        return data.setdefault("transcription_runs", {}).setdefault(project_id, {}).setdefault(job_id, {})

    def get(self, project_id, job_id, run_id):
        if hasattr(self.repo, "db"):
            item = self.collection(project_id, job_id).document(run_id).get().to_dict()
        else:
            with self.repo.lock:
                item = self.local_records(self.repo.read(), project_id, job_id).get(run_id)
        if not item:
            raise HTTPException(404, "전사 실행을 찾을 수 없습니다.")
        return deepcopy(item)

    def list(self, project_id, job_id):
        if hasattr(self.repo, "db"):
            return [d.to_dict() for d in self.collection(project_id, job_id).order_by("created_at", direction=firestore.Query.DESCENDING).limit(20).stream()]
        with self.repo.lock:
            items = self.local_records(self.repo.read(), project_id, job_id).values()
            return deepcopy(sorted(items, key=lambda r: r["created_at"], reverse=True)[:20])

    def create(self, item):
        if hasattr(self.repo, "db"):
            ref = self.collection(item["project_id"], item["job_id"]).document(item["id"])

            @firestore.transactional
            def create(transaction):
                old = ref.get(transaction=transaction).to_dict()
                if old:
                    return old
                transaction.create(ref, item)
                return item

            return create(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            records = self.local_records(data, item["project_id"], item["job_id"])
            result = records.setdefault(item["id"], item)
            self.repo.write(data)
            return deepcopy(result)

    def update(self, item, **changes):
        def replace(old):
            if not old or old["revision"] != item["revision"]:
                raise HTTPException(409, "전사 실행이 변경되었습니다. 새로고침하세요.")
            return {**old, **changes, "updated_at": now(), "revision": old["revision"] + 1}

        if hasattr(self.repo, "db"):
            ref = self.collection(item["project_id"], item["job_id"]).document(item["id"])

            @firestore.transactional
            def update(transaction):
                result = replace(ref.get(transaction=transaction).to_dict())
                transaction.update(ref, result)
                return result

            return update(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            records = self.local_records(data, item["project_id"], item["job_id"])
            result = records[item["id"]] = replace(records.get(item["id"]))
            self.repo.write(data)
            return deepcopy(result)
