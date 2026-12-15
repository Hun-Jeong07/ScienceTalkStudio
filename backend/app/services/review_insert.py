"""Researcher-authored utterances, independently attributed from immutable ASR output."""
import hashlib
import json
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException

from app.schemas.models import now
from app.services.review_undo import load_stack


def between(left, right):
    if left is None:
        key = [right[0] - 1] if right else [0]
    elif right is None:
        key = [left[0] + 1]
    elif right[:len(left)] == left:
        key = left + [right[len(left)] - 1]
    else:
        key = left + [0]
    if len(key) > 64 or (left is not None and not left < key) or (right is not None and not key < right):
        raise HTTPException(422, "이 위치에는 발화를 더 추가할 수 없습니다.")
    return key


def insert(review, project_id, job_id, run_id, payload, user):
    _, job, run, _, originals = review.source(project_id, job_id, run_id, user, write=True)
    metadata, saved = review.repo.snapshot(run)
    active, bases, _ = review.repo.project(run, originals, metadata, saved)
    request_id = str(payload.request_id)
    fingerprint = hashlib.sha256(json.dumps({"operation": "INSERT", **payload.model_dump(mode="json", exclude={"request_id"})}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    previous = review.repo.event(run, request_id)
    guards = []
    if previous:
        if previous.get("operation") != "INSERT":
            raise HTTPException(409, "다른 저장에 사용된 요청 ID입니다.")
        after = previous["after_segments"]
    else:
        if metadata.get("revision", 0) != payload.structure_revision or payload.segment_revisions != {s["id"]: s["revision"] for s in active}:
            raise HTTPException(409, "저장본이 바뀌었습니다. 추가 초안을 보관하고 시각을 다시 확인하세요.")
        if len(active) >= 5000:
            raise HTTPException(422, "이 실행의 활성 발화 5,000개 한도에 도달했습니다.")
        if payload.end_ms > int(job["audio"]["duration_seconds"] * 1000):
            raise HTTPException(422, "추가 시각이 원본 음성 길이를 넘습니다.")
        if any(s["text"].strip() and s["start_ms"] is not None and s["end_ms"] is not None
               and s["start_ms"] < payload.end_ms and payload.start_ms < s["end_ms"] for s in active):
            raise HTTPException(409, "기존 발화와 시각이 겹칩니다. 추가할 범위를 다시 확인하세요.")
        position = next((i for i, s in enumerate(active) if s["start_ms"] is not None and s["start_ms"] >= payload.end_ms), len(active))
        key = between(active[position - 1]["order_key"] if position else None,
                      active[position]["order_key"] if position < len(active) else None)
        after = [{"id": "edit-" + str(uuid5(NAMESPACE_URL, f"review:{run_id}:{request_id}:insert")),
                  "text": payload.text, "speaker_id": "researcher:" + hashlib.sha256(payload.speaker.encode()).hexdigest()[:16],
                  "speaker": payload.speaker, "start_ms": payload.start_ms, "end_ms": payload.end_ms,
                  "timestamp_source": "researcher", "original_start_ms": None, "original_end_ms": None,
                  "original_timestamp_source": "unknown", "original_text": "", "source_segment_ids": [],
                  "source_segments": [], "parent_ids": [], "order_key": key, "candidates": [],
                  "manually_added": True, "agreement": "HUMAN_ADDED", "status": "NEEDS_REVIEW", "revision": 1,
                  "active": True, "reviewed_by": None, "modified_by": user.uid, "updated_at": now(), "reasons": ["MANUAL_INSERT"]}]
        guards = active
    review.repo.restructure(run, bases, [], after, payload.structure_revision, request_id, fingerprint, "INSERT", user,
                            undo_stack=load_stack(review.repo, run, metadata), guards=guards)
    transcript = review.get(project_id, job_id, run_id, user)
    return {"transcript": transcript, "selected_segment_id": after[0]["id"], "operation_id": request_id}
