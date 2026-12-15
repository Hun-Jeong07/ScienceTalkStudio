"""Researcher-authored replacement segments; provider output is never rewritten."""
from copy import deepcopy
import hashlib
import json
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException

from app.schemas.models import now
from app.services.review_undo import load_stack


def valid_time(segment):
    return segment["start_ms"] is not None and segment["end_ms"] is not None and 0 <= segment["start_ms"] < segment["end_ms"]


def created_segment(run, parents, originals, request_id, index, text, start, end, speaker, operation, order_key, user):
    roots = {root for parent in parents for root in parent["source_segment_ids"]}
    source = [s for s in originals if s["id"] in roots]
    if (not source and not all(s.get("manually_added") for s in parents)) or len(source) > 100 or len(order_key) > 64 or len(text) > 5000:
        raise HTTPException(422, "새 발화가 너무 큽니다. 더 작은 범위로 나누세요.")
    known = bool(source) and all(valid_time(s) for s in source)
    internal_ids = {parent.get("speaker_id") for parent in parents if parent.get("speaker_id")}
    speaker_id = next(iter(internal_ids)) if len(internal_ids) == 1 else "researcher:" + hashlib.sha256(speaker.encode()).hexdigest()[:16]
    part = {"id": "edit-" + str(uuid5(NAMESPACE_URL, f"review:{run['id']}:{request_id}:{index}")),
            "text": text, "speaker_id": speaker_id, "speaker": speaker, "start_ms": start, "end_ms": end,
            "timestamp_source": "researcher" if start is not None else "unknown",
            "original_start_ms": min(s["start_ms"] for s in source) if known else None,
            "original_end_ms": max(s["end_ms"] for s in source) if known else None,
            "original_timestamp_source": source[0]["timestamp_source"] if len({s["timestamp_source"] for s in source}) == 1 else "mixed" if source else "unknown",
            "original_text": "\n".join(s["original_text"] for s in source),
            "source_segment_ids": [s["id"] for s in source],
            "source_segments": [{"id": s["id"], "text": s["original_text"], "start_ms": s["start_ms"], "end_ms": s["end_ms"], "timestamp_source": s["timestamp_source"]} for s in source],
            "parent_ids": [s["id"] for s in parents], "order_key": order_key,
            "candidates": [candidate for s in source for candidate in s.get("candidates", [])],
            "agreement": "SINGLE_PROVIDER" if source else "HUMAN_ADDED", "manually_added": any(s.get("manually_added", False) for s in parents), "status": "NEEDS_REVIEW", "revision": 1, "active": True,
            "reviewed_by": None, "modified_by": user.uid, "updated_at": now(), "reasons": [f"MANUAL_{operation}"]}
    if len(json.dumps(part, ensure_ascii=False).encode()) > 150_000:
        raise HTTPException(422, "원본 참조가 너무 큽니다. 더 작은 범위를 선택하세요.")
    return part


def restructure(review, project_id, job_id, run_id, payload, user, operation):
    _, job, run, _, originals = review.source(project_id, job_id, run_id, user, write=True)
    metadata, saved = review.repo.snapshot(run)
    active, bases, _ = review.repo.project(run, originals, metadata, saved)
    request_id = str(payload.request_id)
    fingerprint = hashlib.sha256(json.dumps({"operation": operation, **payload.model_dump(mode="json", exclude={"request_id"})}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    previous = review.repo.event(run, request_id)
    if previous:
        if previous.get("operation") != operation:
            raise HTTPException(409, "다른 저장에 사용된 요청 ID입니다.")
        before, after = previous["before_segments"], previous["after_segments"]
    else:
        if metadata.get("forward_operations", metadata.get("revision", 0)) >= 200:
            raise HTTPException(422, "이 실행의 분할·병합 200회 한도에 도달했습니다.")
        if metadata.get("revision", 0) != payload.structure_revision:
            raise HTTPException(409, "발화 구성이 바뀌었습니다. 저장본을 다시 불러오세요.")
        ids = [payload.segment_id] if operation == "SPLIT" else [payload.left_id, payload.right_id]
        by_id = {s["id"]: s for s in active}
        if any(key not in by_id for key in ids):
            raise HTTPException(409, "분할·병합으로 바뀐 발화입니다. 저장본을 다시 불러오세요.")
        before = [deepcopy(by_id[key]) for key in ids]
        revisions = [payload.revision] if operation == "SPLIT" else [payload.left_revision, payload.right_revision]
        if [s["revision"] for s in before] != revisions:
            raise HTTPException(409, "발화가 수정되었습니다. 저장본을 다시 불러오세요.")
        if operation == "SPLIT":
            parent = before[0]
            offset = payload.text_offset
            text = parent["text"]
            if not 0 < offset < len(text) or not text[:offset].strip() or not text[offset:].strip():
                raise HTTPException(422, "텍스트 안에서 두 발화가 비지 않는 위치를 선택하세요.")
            if valid_time(parent):
                if payload.split_ms is None or not parent["start_ms"] < payload.split_ms < parent["end_ms"]:
                    raise HTTPException(422, "기존 발화의 시작과 종료 사이에 분할 시각을 지정하세요.")
                times = [(parent["start_ms"], payload.split_ms), (payload.split_ms, parent["end_ms"])]
            else:
                if payload.split_ms is not None:
                    raise HTTPException(422, "시간 미상 발화는 먼저 시작·종료를 지정하거나 시각 없이 분할하세요.")
                times = [(None, None), (None, None)]
            keys = [parent["order_key"] + [i] for i in range(2)]
            position = next(i for i, s in enumerate(active) if s["id"] == parent["id"])
            if position + 1 < len(active) and keys[1] >= active[position + 1]["order_key"]:
                from app.services.review_insert import between
                keys = [parent["order_key"], between(parent["order_key"], active[position + 1]["order_key"])]
            after = [created_segment(run, before, originals, request_id, i, chunk, *times[i], parent["speaker"], operation, keys[i], user)
                     for i, chunk in enumerate([text[:offset], text[offset:]])]
        else:
            left, right = before
            position = next(i for i, s in enumerate(active) if s["id"] == left["id"])
            if position + 1 >= len(active) or active[position + 1]["id"] != right["id"]:
                raise HTTPException(422, "목록에서 이웃한 두 발화만 병합할 수 있습니다.")
            known = valid_time(left) and valid_time(right)
            after = [created_segment(run, before, originals, request_id, 0, left["text"] + payload.separator + right["text"],
                                     min(s["start_ms"] for s in before) if known else None,
                                     max(s["end_ms"] for s in before) if known else None,
                                     payload.speaker, operation, left["order_key"], user)]
        duration_ms = int(job["audio"]["duration_seconds"] * 1000)
        if any(s["end_ms"] is not None and s["end_ms"] > duration_ms for s in after):
            raise HTTPException(422, "발화 시각이 원본 음성 길이를 넘습니다. 먼저 시각을 수정하세요.")
    stack = load_stack(review.repo, run, metadata)
    review.repo.restructure(run, bases, before, after, payload.structure_revision, request_id, fingerprint, operation, user, undo_stack=stack)
    transcript = review.get(project_id, job_id, run_id, user)
    selected = after[0]["id"]
    if not any(s["id"] == selected for s in transcript["segments"]):
        selected = transcript["segments"][0]["id"] if transcript["segments"] else ""
    return {"transcript": transcript, "selected_segment_id": selected, "operation_id": request_id}
