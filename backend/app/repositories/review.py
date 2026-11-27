from copy import deepcopy

from fastapi import HTTPException
from firebase_admin import firestore

from app.schemas.models import now


class ReviewRepository:
    """구간 수정본과 감사 이력 두 문서를 같은 트랜잭션에 저장한다."""

    def __init__(self, runs):
        self.runs, self.repo = runs, runs.repo

    def records(self, data, run):
        key = f"{run['project_id']}:{run['job_id']}:{run['id']}"
        return data.setdefault("reviews", {}).setdefault(key, {"segments": {}, "edits": {}})

    def collection(self, run, kind):
        return self.runs.collection(run["project_id"], run["job_id"]).document(run["id"]).collection(kind)

    def segments(self, run):
        if hasattr(self.repo, "db"):
            return {doc.id: doc.to_dict() for doc in self.collection(run, "segments").stream()}
        with self.repo.lock:
            return deepcopy(self.records(self.repo.read(), run)["segments"])

    @staticmethod
    def current(base, saved, source_hash):
        if saved is None:
            return deepcopy(base)
        if saved.get("source_result_sha256") != source_hash:
            raise HTTPException(409, "수정본의 원본 참조가 다릅니다.")
        return {**base, **{key: saved[key] for key in ("text", "speaker", "status", "revision", "reviewed_by", "modified_by", "updated_at", "start_ms", "end_ms", "timestamp_source", "original_start_ms", "original_end_ms", "original_timestamp_source") if key in saved}}

    def save(self, run, base, payload, user, fingerprint):
        source_hash = run["providers"]["cloudflare"]["result_sha256"]
        request_id = str(payload.request_id)

        def change(saved, previous):
            current = self.current(base, saved, source_hash)
            if previous:
                if previous["segment_id"] != base["id"] or previous["editor_uid"] != user.uid or previous["fingerprint"] != fingerprint or previous["after"]["revision"] != current["revision"]:
                    raise HTTPException(409, "이미 처리되었거나 다른 내용의 저장 요청입니다. 저장본을 다시 불러오세요.")
                return current, None
            if current["revision"] != payload.revision:
                raise HTTPException(409, "다른 창에서 수정되었습니다. 초안을 보관한 뒤 저장본을 다시 불러오세요.")
            changes = payload.model_dump(include={"text", "speaker", "status"})
            if payload.timing is not None:
                timing = payload.timing.model_dump()
                if any(current[key] != value for key, value in timing.items()):
                    changes.update(timing, timestamp_source="researcher" if timing["start_ms"] is not None else "unknown",
                                   original_start_ms=base["start_ms"], original_end_ms=base["end_ms"],
                                   original_timestamp_source=base["timestamp_source"])
            if all(current.get(key) == value for key, value in changes.items()):
                return current, None
            timestamp = now()
            result = {**current, **changes, "revision": current["revision"] + 1, "updated_at": timestamp,
                      "modified_by": user.uid, "reviewed_by": user.uid if payload.status == "REVIEWED" else None}
            event = {"id": request_id, "segment_id": base["id"], "editor_uid": user.uid, "editor_name": user.display_name,
                     "created_at": timestamp, "fingerprint": fingerprint, "source_result_sha256": source_hash,
                     "before": current, "after": result}
            return result, event

        if hasattr(self.repo, "db"):
            segment_ref = self.collection(run, "segments").document(base["id"])
            event_ref = self.collection(run, "edits").document(request_id)

            @firestore.transactional
            def save(transaction):
                saved = segment_ref.get(transaction=transaction).to_dict()
                previous = event_ref.get(transaction=transaction).to_dict()
                result, event = change(saved, previous)
                if event:
                    transaction.set(segment_ref, {**result, "source_result_sha256": source_hash})
                    transaction.create(event_ref, event)
                return result

            return save(self.repo.db.transaction())
        with self.repo.lock:
            data = self.repo.read()
            records = self.records(data, run)
            result, event = change(records["segments"].get(base["id"]), records["edits"].get(request_id))
            if event:
                records["segments"][base["id"]] = {**result, "source_result_sha256": source_hash}
                records["edits"][request_id] = event
                self.repo.write(data)
            return deepcopy(result)

    def history(self, run, offset, limit):
        if hasattr(self.repo, "db"):
            events = [d.to_dict() for d in self.collection(run, "edits").order_by("created_at", direction=firestore.Query.DESCENDING).offset(offset).limit(limit + 1).stream()]
        else:
            with self.repo.lock:
                records = self.records(self.repo.read(), run)
                events = deepcopy(sorted(records["edits"].values(), key=lambda e: e["created_at"], reverse=True)[offset:offset + limit + 1])
        return {"items": [{k: v for k, v in event.items() if k != "fingerprint"} for event in events[:limit]],
                "next_offset": offset + limit if len(events) > limit else None}
