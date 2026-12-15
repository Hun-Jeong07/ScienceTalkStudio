"""List explicit deletions and restore one without replaying intervening edits."""
import hashlib
import json

from fastapi import HTTPException

from app.schemas.models import now
from app.services.review_insert import between
from app.services.review_undo import load_stack, operation_kind
from app.services.review_source import review_source_hash


def is_manual(segment):
    return (segment.get("manually_added") and segment.get("source_segment_ids") == []
            and not segment.get("candidates") and segment.get("agreement") == "HUMAN_ADDED")


def deletion_candidates(review, run, metadata, saved, bases):
    source_hash = review_source_hash(run)
    legacy = None
    result = []
    for key, record in saved.items():
        if record.get("active", True) or record.get("replaced_by") or not is_manual(bases[key]):
            continue
        event_id = record.get("deleted_by_event_id")
        if "deleted_by_event_id" not in record:
            # 0.20 deletions already have stack entries; no migration or history scan is needed.
            if legacy is None:
                legacy = {k: e["event_id"] for e in load_stack(review.repo, run, metadata)
                          for k, revision in e["before_revisions"].items()
                          if k in saved and revision == saved[k]["revision"]}
            event_id = legacy.get(key)
        if not event_id:
            continue
        event = review.repo.event(run, event_id)
        if (not event or event.get("source_result_sha256") != source_hash
                or not (event.get("operation") == "DELETE" or
                        event.get("operation") == "REDO" and operation_kind(event) == "DELETE" or
                        event.get("operation") == "UNDO" and operation_kind(event) == "RESTORE")
                or event.get("after_segments") != []
                or not any(s["id"] == key and s["revision"] + 1 == record["revision"] for s in event.get("before_segments", []))):
            continue
        result.append((review.repo.current(bases[key], record, source_hash), event))
    return sorted(result, key=lambda item: (item[1]["created_at"], item[0]["id"]), reverse=True)


def blocked_reason(segment, active, metadata):
    if len(active) >= 5000:
        return "활성 발화 5,000개 한도에 도달했습니다."
    if metadata.get("forward_operations", metadata.get("revision", 0)) >= 200:
        return "발화 구성 변경 200회 한도에 도달했습니다."
    if segment["text"].strip() and segment["start_ms"] is not None and segment["end_ms"] is not None:
        if any(s["text"].strip() and s["start_ms"] is not None and s["end_ms"] is not None
               and s["start_ms"] < segment["end_ms"] and segment["start_ms"] < s["end_ms"] for s in active):
            return "기존 발화와 시각이 겹칩니다. 저장된 시각을 먼저 확인하세요."
    return ""


def deleted(review, project_id, job_id, run_id, user):
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user)
    metadata, saved = review.repo.snapshot(run)
    active, bases, _ = review.repo.project(run, originals, metadata, saved)
    items = []
    for segment, event in deletion_candidates(review, run, metadata, saved, bases):
        reason = blocked_reason(segment, active, metadata)
        items.append({"segment": segment, "deletion_event_id": event["id"], "deleted_at": event["created_at"],
                      "deleted_by": event["editor_name"], "can_restore": not reason, "blocked_reason": reason})
    return {"structure_revision": metadata.get("revision", 0), "segment_revisions": {s["id"]: s["revision"] for s in active},
            "source_sha256": run["source_sha256"], "result_sha256": review_source_hash(run), "items": items}


def restore(review, project_id, job_id, run_id, payload, user):
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user, write=True)
    metadata, saved = review.repo.snapshot(run)
    active, bases, _ = review.repo.project(run, originals, metadata, saved)
    request_id = str(payload.request_id)
    fingerprint = hashlib.sha256(json.dumps({"operation": "RESTORE", **payload.model_dump(mode="json", exclude={"request_id"})}, sort_keys=True).encode()).hexdigest()
    previous = review.repo.event(run, request_id)
    guards = []
    requested = payload.items if hasattr(payload, "items") else [payload]
    if previous:
        if previous.get("operation") != "RESTORE":
            raise HTTPException(409, "다른 저장에 사용된 요청 ID입니다.")
        after = previous["after_segments"]
        targets = [{**segment, "revision": segment["revision"] - 1} for segment in after]
    else:
        if (metadata.get("revision", 0) != payload.structure_revision
                or payload.segment_revisions != {s["id"]: s["revision"] for s in active}):
            raise HTTPException(409, "저장본이 바뀌었습니다. 삭제 목록을 다시 불러오세요.")
        candidates = {s["id"]: (s, e) for s, e in deletion_candidates(review, run, metadata, saved, bases)}
        targets = []
        for item in requested:
            candidate = candidates.get(item.segment_id)
            if not candidate or candidate[0]["revision"] != item.revision or candidate[1]["id"] != str(item.deletion_event_id):
                raise HTTPException(409, "이미 복원됐거나 삭제 상태가 바뀌었습니다. 목록을 다시 불러오세요.")
            targets.append(candidate[0])
        if len(active) + len(targets) > 5000:
            raise HTTPException(422, "활성 발화 5,000개 한도를 초과합니다.")
        targets.sort(key=lambda segment: (segment["order_key"], segment["id"]))
        planned = list(active)
        after = []
        timestamp = now()
        for target in targets:
            reason = blocked_reason(target, planned, metadata)
            if reason:
                raise HTTPException(409, f"{target['speaker']}: {reason} 선택 항목 전체를 저장하지 않았습니다.")
            key = target["order_key"]
            if any(segment["order_key"] == key for segment in planned):
                position = next((i for i, segment in enumerate(planned) if segment["order_key"] >= key), len(planned))
                key = between(planned[position - 1]["order_key"] if position else None,
                              planned[position]["order_key"] if position < len(planned) else None)
            restored = {**target, "active": True, "replaced_by": [], "order_key": key, "revision": target["revision"] + 1,
                        "updated_at": timestamp, "modified_by": user.uid}
            after.append(restored)
            planned = sorted([*planned, restored], key=lambda segment: segment["order_key"])
        guards = active
    stack = load_stack(review.repo, run, metadata)
    # Rebase only the inactive versions consumed by this atomic restore.
    for target, restored in zip(targets, after):
        for entry in stack:
            if entry["before_revisions"].get(target["id"]) == target["revision"]:
                entry["before_revisions"][target["id"]] = restored["revision"]
    events = {item.segment_id: str(item.deletion_event_id) for item in requested}
    review.repo.restructure(run, bases, [], after, payload.structure_revision, request_id, fingerprint, "RESTORE", user,
                            undo_stack=stack, guards=guards, restore_from={"segments": targets, "event_ids": events})
    return {"transcript": review.get(project_id, job_id, run_id, user), "selected_segment_id": after[0]["id"], "operation_id": request_id}
