"""Append-only structural undo/redo with monotonic segment revisions."""
from copy import deepcopy
import hashlib
import json

from fastapi import HTTPException


def stack_entry(event):
    return {"event_id": event["id"],
            "before_revisions": {s["id"]: s["revision"] + 1 for s in event["before_segments"]},
            "after_revisions": {s["id"]: s["revision"] for s in event["after_segments"]}}


def load_stack(repo, run, metadata):
    if "undo_stack" in metadata:
        return deepcopy(metadata["undo_stack"])
    revision = metadata.get("revision", 0)
    if not revision:
        return []
    events = repo.structural_events(run, revision)
    source_hash = run["providers"]["cloudflare"]["result_sha256"]
    if (len(events) != revision or revision > 200
            or any(e.get("operation") not in {"SPLIT", "MERGE", "INSERT", "DELETE", "RESTORE", "DEDUPLICATE", "RESTORE_DUPLICATE"} or e["after_structure_revision"] != i + 1
                   or e.get("source_result_sha256") != source_hash for i, e in enumerate(events))):
        raise HTTPException(409, "이전 구성 이력을 확인할 수 없습니다. 되돌리기를 중단했습니다.")
    return [stack_entry(e) for e in events]


def load_redo_stack(repo, run, metadata):
    if "redo_stack" in metadata:
        return deepcopy(metadata["redo_stack"])
    revision = metadata.get("revision", 0)
    if not revision:
        return []
    # 0.15 stored UNDO events but no redo stack. Only the contiguous UNDO tail is eligible.
    events = repo.recent_structural_events(run, revision)
    tail = []
    source_hash = run["providers"]["cloudflare"]["result_sha256"]
    for event in events:
        if event.get("operation") != "UNDO":
            break
        if (len(tail) >= 200 or event.get("after_structure_revision") != revision - len(tail)
                or event.get("source_result_sha256") != source_hash or operation_kind(event) not in {"SPLIT", "MERGE", "INSERT", "DELETE", "RESTORE", "DEDUPLICATE", "RESTORE_DUPLICATE"}):
            raise HTTPException(409, "이전 되돌리기 이력을 확인할 수 없습니다.")
        tail.append(event)
    return [stack_entry(e) for e in reversed(tail)]


def operation_kind(event):
    operation = event.get("operation")
    return event.get(f"{operation.lower()}_of_operation") if operation in {"UNDO", "REDO"} else operation


def blocked_reason(target, entry, saved, source_hash, direction="UNDO"):
    allowed = {"SPLIT", "MERGE", "INSERT", "DELETE", "RESTORE", "DEDUPLICATE", "RESTORE_DUPLICATE", "REDO"} if direction == "UNDO" else {"UNDO"}
    if (not target or target.get("operation") not in allowed or operation_kind(target) not in {"SPLIT", "MERGE", "INSERT", "DELETE", "RESTORE", "DEDUPLICATE", "RESTORE_DUPLICATE"}
            or target.get("source_result_sha256") != source_hash):
        return "되돌릴 이력의 원본 참조가 다릅니다."
    for key, revision in entry["after_revisions"].items():
        s = saved.get(key) or {}
        if s.get("source_result_sha256") != source_hash or not s.get("active", True) or s.get("revision") != revision:
            return ("구성 변경 후 대상 발화가 변경되어 되돌릴 수 없습니다." if direction == "UNDO"
                    else "되돌린 후 대상 발화가 변경되어 다시 실행할 수 없습니다.")
    for key, revision in entry["before_revisions"].items():
        s = saved.get(key) or {}
        if s.get("source_result_sha256") != source_hash or s.get("active", True) or s.get("revision") != revision:
            return "복원할 이전 발화가 변경되어 되돌릴 수 없습니다."
    return ""


def history_state(repo, run, metadata, saved, direction):
    permission = "can_undo" if direction == "UNDO" else "can_redo"
    try:
        stack = (load_stack if direction == "UNDO" else load_redo_stack)(repo, run, metadata)
        if not stack:
            return None
        entry = stack[-1]
        target = repo.event(run, entry["event_id"])
        reason = blocked_reason(target, entry, saved, run["providers"]["cloudflare"]["result_sha256"], direction)
        if not target:
            raise HTTPException(409, reason)
        fields = ("id", "text", "speaker", "start_ms", "end_ms", "status", "revision")
        preview = lambda s: {key: s[key] for key in fields}
        return {"event_id": target["id"], "operation": operation_kind(target), permission: not reason,
                "blocked_reason": reason, "created_at": target["created_at"],
                "current_segments": [preview(saved.get(s["id"]) or s) for s in target["after_segments"]],
                "restored_segments": [preview(s) for s in target["before_segments"]]}
    except HTTPException as error:
        return {"event_id": None, "operation": None, permission: False, "blocked_reason": error.detail,
                "current_segments": [], "restored_segments": []}


def undo_state(repo, run, metadata, saved):
    return history_state(repo, run, metadata, saved, "UNDO")


def redo_state(repo, run, metadata, saved):
    return history_state(repo, run, metadata, saved, "REDO")


def replay(review, project_id, job_id, run_id, payload, user, direction):
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user, write=True)
    metadata, saved = review.repo.snapshot(run)
    review.repo.project(run, originals, metadata, saved)  # Validate all source references first.
    request_id = str(payload.request_id)
    fingerprint = hashlib.sha256(json.dumps({"operation": direction, **payload.model_dump(mode="json", exclude={"request_id"})}, sort_keys=True).encode()).hexdigest()
    target = review.repo.event(run, str(payload.target_event_id))
    allowed = {"SPLIT", "MERGE", "INSERT", "DELETE", "RESTORE", "DEDUPLICATE", "RESTORE_DUPLICATE", "REDO"} if direction == "UNDO" else {"UNDO"}
    if not target or target.get("operation") not in allowed:
        raise HTTPException(409, "선택한 발화 구성 이력을 실행할 수 없습니다.")
    stack = load_stack(review.repo, run, metadata)
    redo_stack = load_redo_stack(review.repo, run, metadata)
    if direction == "UNDO":
        review.repo.undo(run, stack, target, payload.structure_revision, request_id, fingerprint, user, redo_stack=redo_stack)
    else:
        review.repo.redo(run, stack, redo_stack, target, payload.structure_revision, request_id, fingerprint, user)
    transcript = review.get(project_id, job_id, run_id, user)
    selected = target["before_segments"][0]["id"] if target["before_segments"] else ""
    if not any(s["id"] == selected for s in transcript["segments"]):
        selected = transcript["segments"][0]["id"] if transcript["segments"] else ""
    return {"transcript": transcript, "selected_segment_id": selected, "operation_id": request_id}


def undo(review, project_id, job_id, run_id, payload, user):
    return replay(review, project_id, job_id, run_id, payload, user, "UNDO")


def redo(review, project_id, job_id, run_id, payload, user):
    return replay(review, project_id, job_id, run_id, payload, user, "REDO")
