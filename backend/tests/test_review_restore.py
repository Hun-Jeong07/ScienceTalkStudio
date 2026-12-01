from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_review import completed, edit
from test_review_insert import add
from test_review_delete import remove
from test_review_structure import split, split_payload
from test_review_undo import undo
from test_review_redo import redo
from test_uploads import OWNER, OTHER, ADMIN, setup


def listing(client, path):
    response = client.get(path + "/deleted", headers=OWNER)
    assert response.status_code == 200, response.text
    return response.json()


def payload(data, item=None, **changes):
    item = item or data["items"][0]
    return {"request_id": str(uuid4()), "structure_revision": data["structure_revision"],
            "segment_revisions": data["segment_revisions"], "segment_id": item["segment"]["id"],
            "revision": item["segment"]["revision"], "deletion_event_id": item["deletion_event_id"], **changes}


def restore(client, path, body):
    response = client.post(path + "/restore", headers=OWNER, json=body)
    assert response.status_code == 200, response.text
    return response.json()["transcript"]


def two_deleted(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch)
    source = client.get(path, headers=OWNER).json()
    current, _ = add(client, path, source, text="  먼저 삭제할 발화  ", start_ms=1000, end_ms=1300)
    first = current["segments"][-1]
    current, _ = add(client, path, current, text="나중 삭제할 발화", start_ms=1500, end_ms=1800)
    second = current["segments"][-1]
    current, _ = remove(client, path, current, first)
    current, _ = remove(client, path, current, second)
    return client, app, path, settings, job, run, source, first, second


def test_select_older_deletion_restores_only_selected_and_keeps_originals_history_exports(setup, monkeypatch):
    client, app, path, settings, job, run, original, first, second = two_deleted(setup, monkeypatch)
    records = app.state.review.repo.segments(run)
    history = client.get(path + "/history", headers=OWNER).json()["items"]
    data = listing(client, path)
    assert {i["segment"]["id"] for i in data["items"]} == {first["id"], second["id"]}
    assert all(i["can_restore"] and i["deleted_at"] and i["deleted_by"] for i in data["items"])
    assert app.state.review.repo.segments(run) == records
    chosen = next(i for i in data["items"] if i["segment"]["id"] == first["id"])
    body = payload(data, chosen)
    restored = restore(client, path, body)
    assert restored["segments"][0] == original["segments"][0]
    assert restored["segments"][1]["id"] == first["id"] and restored["segments"][1]["text"] == first["text"]
    assert restored["segments"][1]["revision"] == 3
    assert [i["segment"]["id"] for i in listing(client, path)["items"]] == [second["id"]]
    assert restore(client, path, body) == restored
    assert TestClient(create_app(settings)).get(path, headers=OWNER).json() == restored
    saved = app.state.review.repo.segments(run)
    assert saved[second["id"]] == records[second["id"]] and len(saved) == len(records)
    assert saved[first["id"]]["created_base"] == records[first["id"]]["created_base"]
    exported = client.get(path + "/export?format=json", headers=OWNER).json()
    assert all(e in exported["edits"] for e in history)
    event = next(e for e in exported["edits"] if e.get("operation") == "RESTORE")
    assert event["before"] is None and event["restore_of_event_id"] == chosen["deletion_event_id"]
    assert first["text"] in client.get(path + "/export?format=txt", headers=OWNER).text
    assert second["text"] not in client.get(path + "/export?format=csv", headers=OWNER).text
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1


def test_selected_restore_undo_redo_then_older_deletes_preserve_stack_order(setup, monkeypatch):
    client, _, path, _, _, _, _, first, second = two_deleted(setup, monkeypatch)
    data = listing(client, path)
    current = restore(client, path, payload(data, next(i for i in data["items"] if i["segment"]["id"] == first["id"])))
    current, _ = undo(client, path, current)
    assert len(listing(client, path)["items"]) == 2
    current, _ = redo(client, path, current)
    assert len(listing(client, path)["items"]) == 1
    current, _ = undo(client, path, current)
    current, _ = undo(client, path, current)  # Undo the later DELETE, not the selected earlier one.
    assert current["segments"][-1]["id"] == second["id"]
    current, _ = undo(client, path, current)
    assert {s["id"] for s in current["segments"]} >= {first["id"], second["id"]}
    assert listing(client, path)["items"] == []


def test_legacy_020_deletion_reads_without_migration_and_excludes_split_or_undo_insert(setup, monkeypatch):
    client, app, path, _, _, run, _, first, _ = two_deleted(setup, monkeypatch)
    repo = app.state.review.repo
    with repo.repo.lock:
        data = repo.repo.read()
        for record in repo.records(data, run)["segments"].values(): record.pop("deleted_by_event_id", None)
        repo.repo.write(data)
    before = repo.segments(run)
    data = listing(client, path)
    assert len(data["items"]) == 2 and repo.segments(run) == before
    current = restore(client, path, payload(data, next(i for i in data["items"] if i["segment"]["id"] == first["id"])))
    manual = current["segments"][-1]
    divided = split(client, path, split_payload(current, segment_id=manual["id"], revision=manual["revision"], text_offset=4, split_ms=1150))
    assert first["id"] not in [i["segment"]["id"] for i in listing(client, path)["items"]]
    current, _ = undo(client, path, divided)
    current, _ = undo(client, path, current)
    # Undo RESTORE is an explicit recoverable removal.
    assert len(listing(client, path)["items"]) == 2


@pytest.mark.parametrize("changes", [{"revision": 99}, {"revision": True}, {"structure_revision": 0},
                                     {"segment_revisions": {}}, {"deletion_event_id": str(uuid4())},
                                     {"segment_id": "../bad"}, {"text": "forged"}])
def test_invalid_stale_and_forged_restore_never_write(setup, monkeypatch, changes):
    client, app, path, _, _, run, *_ = two_deleted(setup, monkeypatch)
    data = listing(client, path)
    before = app.state.review.repo.snapshot(run)
    response = client.post(path + "/restore", headers=OWNER, json=payload(data, **changes))
    assert response.status_code in {409, 422}
    assert app.state.review.repo.snapshot(run) == before


def test_overlap_and_concurrent_active_timing_change_block_restore(setup, monkeypatch):
    client, app, path, _, _, _, _, first, _ = two_deleted(setup, monkeypatch)
    data = listing(client, path)
    body = payload(data, next(i for i in data["items"] if i["segment"]["id"] == first["id"]))
    original = client.get(path, headers=OWNER).json()["segments"][0]
    commit = app.state.review.repo.restructure
    def race(*args, **kwargs):
        response, _ = edit(client, path, original, text=original["text"], timing={"start_ms": 0, "end_ms": 1400})
        assert response.status_code == 200
        return commit(*args, **kwargs)
    monkeypatch.setattr(app.state.review.repo, "restructure", race)
    assert client.post(path + "/restore", headers=OWNER, json=body).status_code == 409
    monkeypatch.setattr(app.state.review.repo, "restructure", commit)
    data = listing(client, path)
    chosen = next(i for i in data["items"] if i["segment"]["id"] == first["id"])
    assert not chosen["can_restore"] and "겹칩니다" in chosen["blocked_reason"]
    assert client.post(path + "/restore", headers=OWNER, json=payload(data, chosen)).status_code == 409


def test_concurrent_restore_one_winner_and_second_uuid_rejected(setup, monkeypatch):
    client, _, path, *_ = two_deleted(setup, monkeypatch)
    data = listing(client, path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda body: client.post(path + "/restore", headers=OWNER, json=body).status_code,
                              [payload(data), payload(data)]))
    assert sorted(codes) == [200, 409]


def test_order_key_collision_restores_with_unique_position_and_edit_keeps_position(setup, monkeypatch):
    client, _, path, _, _, _, _, first, _ = two_deleted(setup, monkeypatch)
    current = client.get(path, headers=OWNER).json()
    current, _ = add(client, path, current, text="다른 구간 발화", start_ms=1800, end_ms=1900)
    data = listing(client, path)
    chosen = next(i for i in data["items"] if i["segment"]["id"] == first["id"])
    current = restore(client, path, payload(data, chosen))
    keys = [tuple(s["order_key"]) for s in current["segments"]]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    target = next(s for s in current["segments"] if s["id"] == first["id"])
    edit(client, path, target, text=target["text"], speaker=target["speaker"], status=target["status"])
    assert next(s for s in client.get(path, headers=OWNER).json()["segments"] if s["id"] == first["id"])["order_key"] == target["order_key"]


def test_read_only_archive_and_unauthenticated_restore_permissions(setup, monkeypatch):
    client, _, path, _, job, *_ = two_deleted(setup, monkeypatch)
    body = payload(listing(client, path))
    assert client.get(path + "/deleted").status_code == 401
    assert client.post(path + "/restore", json=body).status_code == 401
    for user in [OTHER, ADMIN]: assert client.post(path + "/restore", headers=user, json=body).status_code == 404
    profile = client.get("/api/v1/me", headers=OTHER).json()
    project = f"/api/v1/projects/{job['project_id']}"
    client.post(project + "/collaborators", headers=OWNER, json={"revision": 1, "email": profile["email"]})
    assert client.get(path + "/deleted", headers=OTHER).status_code == 200
    assert client.post(path + "/restore", headers=OTHER, json=body).status_code == 404
    client.request("DELETE", project, headers=OWNER, json={"revision": 2})
    assert client.post(path + "/restore", headers=OWNER, json=body).status_code == 409


def test_undo_insert_is_not_a_deleted_item_and_reviewed_unknown_time_restores_exactly(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    current, _ = add(client, path, client.get(path, headers=OWNER).json())
    current, _ = undo(client, path, current)
    assert listing(client, path)["items"] == []
    current, _ = redo(client, path, current)
    target = current["segments"][-1]
    response, _ = edit(client, path, target, text=target["text"], speaker=target["speaker"], timing={"start_ms": None, "end_ms": None})
    assert response.status_code == 200
    reviewed = response.json()
    current = client.get(path, headers=OWNER).json()
    current, _ = remove(client, path, current)
    current = restore(client, path, payload(listing(client, path)))
    actual = current["segments"][-1]
    for key in ["text", "speaker", "start_ms", "end_ms", "status", "reviewed_by", "manually_added", "original_text", "source_segment_ids"]:
        assert actual[key] == reviewed[key]


def test_forward_limit_is_explained_without_writes(setup, monkeypatch):
    client, app, path, _, _, run, *_ = two_deleted(setup, monkeypatch)
    repo = app.state.review.repo
    with repo.repo.lock:
        data = repo.repo.read(); repo.records(data, run)["structure"]["forward_operations"] = 200; repo.repo.write(data)
    before = repo.snapshot(run)
    data = listing(client, path)
    assert all(not item["can_restore"] and "200회" in item["blocked_reason"] for item in data["items"])
    assert client.post(path + "/restore", headers=OWNER, json=payload(data)).status_code == 409
    assert repo.snapshot(run) == before
