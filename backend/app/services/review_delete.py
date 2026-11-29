"""Recoverable removal of wholly researcher-authored utterances."""
import hashlib
import json

from fastapi import HTTPException

from app.services.review_undo import load_stack


def delete(review, project_id, job_id, run_id, payload, user):
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user, write=True)
    metadata, saved = review.repo.snapshot(run)
    active, bases, _ = review.repo.project(run, originals, metadata, saved)
    request_id = str(payload.request_id)
    fingerprint = hashlib.sha256(json.dumps({"operation": "DELETE", **payload.model_dump(mode="json", exclude={"request_id"})}, sort_keys=True).encode()).hexdigest()
    previous = review.repo.event(run, request_id)
    if previous:
        if previous.get("operation") != "DELETE":
            raise HTTPException(409, "다른 저장에 사용된 요청 ID입니다.")
        before = previous["before_segments"]
    else:
        if metadata.get("revision", 0) != payload.structure_revision:
            raise HTTPException(409, "발화 구성이 바뀌었습니다. 저장본을 다시 불러오세요.")
        target = next((s for s in active if s["id"] == payload.segment_id), None)
        if not target or target["revision"] != payload.revision:
            raise HTTPException(409, "발화가 수정되었거나 제외되었습니다. 저장본을 다시 불러오세요.")
        if (not target.get("manually_added") or target.get("source_segment_ids") != []
                or target.get("candidates") or target.get("agreement") != "HUMAN_ADDED"):
            raise HTTPException(422, "ASR 원문이 없는 직접 추가 발화만 삭제할 수 있습니다.")
        before = [target]
    review.repo.restructure(run, bases, before, [], payload.structure_revision, request_id, fingerprint, "DELETE", user,
                            undo_stack=load_stack(review.repo, run, metadata))
    transcript = review.get(project_id, job_id, run_id, user)
    segments = transcript["segments"]
    neighbor = next((s for s in segments if s["order_key"] > before[0]["order_key"]), segments[-1] if segments else None)
    selected = neighbor["id"] if neighbor else ""
    return {"transcript": transcript, "selected_segment_id": selected, "operation_id": request_id}
