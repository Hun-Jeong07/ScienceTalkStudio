"""Append-only structural undo with monotonic segment revisions."""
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
            or any(e.get("operation") not in {"SPLIT", "MERGE"} or e["after_structure_revision"] != i + 1
                   or e.get("source_result_sha256") != source_hash for i, e in enumerate(events))):
        raise HTTPException(409, "이전 구성 이력을 확인할 수 없습니다. 되돌리기를 중단했습니다.")
    return [stack_entry(e) for e in events]


def blocked_reason(target, entry, saved, source_hash):
    if not target or target.get("operation") not in {"SPLIT", "MERGE"} or target.get("source_result_sha256") != source_hash:
        return "되돌릴 이력의 원본 참조가 다릅니다."
    for key, revision in entry["after_revisions"].items():
        s = saved.get(key) or {}
        if s.get("source_result_sha256") != source_hash or not s.get("active", True) or s.get("revision") != revision:
            return "분할·병합 후 대상 발화가 변경되어 되돌릴 수 없습니다."
    for key, revision in entry["before_revisions"].items():
        s = saved.get(key) or {}
        if s.get("source_result_sha256") != source_hash or s.get("active", True) or s.get("revision") != revision:
            return "복원할 이전 발화가 변경되어 되돌릴 수 없습니다."
    return ""


def undo_state(repo, run, metadata, saved):
    try:
        stack = load_stack(repo, run, metadata)
        if not stack:
            return None
        entry = stack[-1]
        target = repo.event(run, entry["event_id"])
        reason = blocked_reason(target, entry, saved, run["providers"]["cloudflare"]["result_sha256"])
        if not target:
            raise HTTPException(409, reason)
        fields = ("id", "text", "speaker", "start_ms", "end_ms", "status", "revision")
        preview = lambda s: {key: s[key] for key in fields}
        return {"event_id": target["id"], "operation": target["operation"], "can_undo": not reason,
                "blocked_reason": reason, "created_at": target["created_at"],
                "current_segments": [preview(saved.get(s["id"]) or s) for s in target["after_segments"]],
                "restored_segments": [preview(s) for s in target["before_segments"]]}
    except HTTPException as error:
        return {"event_id": None, "operation": None, "can_undo": False, "blocked_reason": error.detail,
                "current_segments": [], "restored_segments": []}


def undo(review, project_id, job_id, run_id, payload, user):
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user, write=True)
    metadata, saved = review.repo.snapshot(run)
    review.repo.project(run, originals, metadata, saved)  # Validate all source references first.
    request_id = str(payload.request_id)
    fingerprint = hashlib.sha256(json.dumps({"operation": "UNDO", **payload.model_dump(mode="json", exclude={"request_id"})}, sort_keys=True).encode()).hexdigest()
    target = review.repo.event(run, str(payload.target_event_id))
    if not target or target.get("operation") not in {"SPLIT", "MERGE"}:
        raise HTTPException(409, "되돌릴 분할·병합 이력을 찾을 수 없습니다.")
    stack = load_stack(review.repo, run, metadata)
    review.repo.undo(run, stack, target, payload.structure_revision, request_id, fingerprint, user)
    transcript = review.get(project_id, job_id, run_id, user)
    selected = target["before_segments"][0]["id"]
    if not any(s["id"] == selected for s in transcript["segments"]):
        selected = transcript["segments"][0]["id"] if transcript["segments"] else ""
    return {"transcript": transcript, "selected_segment_id": selected, "operation_id": request_id}
