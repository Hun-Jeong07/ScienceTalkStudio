from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_review import edit
from test_review_restore import listing, payload as single_payload, restore, two_deleted
from test_review_undo import undo
from test_review_redo import redo
from test_uploads import OWNER, OTHER, ADMIN, setup


def payload(data, **changes):
    return {"request_id": str(uuid4()), "structure_revision": data["structure_revision"],
            "segment_revisions": data["segment_revisions"], "items": [
                {"segment_id": item["segment"]["id"], "revision": item["segment"]["revision"], "deletion_event_id": item["deletion_event_id"]}
                for item in data["items"]], **changes}


def batch(client, path, body):
    response = client.post(path + "/restore-batch", headers=OWNER, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_atomic_batch_same_ids_one_event_restart_exports_and_idempotency(setup, monkeypatch):
    client, app, path, settings, job, run, original, first, second = two_deleted(setup, monkeypatch)
    metadata, records = app.state.review.repo.snapshot(run)
    history = client.get(path + "/history", headers=OWNER).json()["items"]
    body = payload(listing(client, path))
    result = batch(client, path, body)
    current = result["transcript"]
    assert [s["id"] for s in current["segments"]] == [original["segments"][0]["id"], first["id"], second["id"]]
    assert current["structure_revision"] == metadata["revision"] + 1
    assert all(s["revision"] == 3 for s in current["segments"][1:])
    assert current["segments"][0] == original["segments"][0]
    assert batch(client, path, body) == result
    assert TestClient(create_app(settings)).get(path, headers=OWNER).json() == current
    assert listing(client, path)["items"] == []
    after_meta, after_records = app.state.review.repo.snapshot(run)
    assert len(after_records) == len(records)
    assert after_meta["forward_operations"] == metadata["forward_operations"] + 1
    for item in [first, second]:
        assert after_records[item["id"]]["created_base"] == records[item["id"]]["created_base"]
    exported = client.get(path + "/export?format=json", headers=OWNER).json()
    assert len(exported["edits"]) == len(history) + 1 and all(e in exported["edits"] for e in history)
    event = next(e for e in exported["edits"] if e.get("operation") == "RESTORE")
    assert event["before_segments"] == [] and len(event["after_segments"]) == 2
    assert set(event["restore_of_event_ids"]) == {i["deletion_event_id"] for i in body["items"]}
    txt = client.get(path + "/export?format=txt", headers=OWNER).text
    assert first["text"] in txt and second["text"] in txt
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1


def test_batch_undo_redo_and_subset_restore_from_shared_undo_event(setup, monkeypatch):
    client, _, path, _, _, _, _, first, second = two_deleted(setup, monkeypatch)
    current = batch(client, path, payload(listing(client, path)))["transcript"]
    current, _ = undo(client, path, current)
    data = listing(client, path)
    assert len(data["items"]) == 2 and len({i["deletion_event_id"] for i in data["items"]}) == 1
    current, _ = redo(client, path, current)
    assert listing(client, path)["items"] == []
    current, _ = undo(client, path, current)
    data = listing(client, path)
    chosen = next(i for i in data["items"] if i["segment"]["id"] == first["id"])
    current = restore(client, path, single_payload(data, chosen))
    assert current["structure_redo"] is None
    assert [i["segment"]["id"] for i in listing(client, path)["items"]] == [second["id"]]


def test_batch_replay_rebases_both_older_delete_entries(setup, monkeypatch):
    client, _, path, _, _, _, _, first, second = two_deleted(setup, monkeypatch)
    current = batch(client, path, payload(listing(client, path)))["transcript"]
    current, _ = undo(client, path, current)
    current, _ = redo(client, path, current)
    for _ in range(3): current, _ = undo(client, path, current)
    assert {s["id"] for s in current["segments"]} >= {first["id"], second["id"]}
    assert listing(client, path)["items"] == []


@pytest.mark.parametrize("problem", ["empty", "duplicate", "over_limit", "stale_item", "stale_active", "wrong_event", "forged"])
def test_one_invalid_item_rolls_back_entire_batch(setup, monkeypatch, problem):
    client, app, path, _, _, run, *_ = two_deleted(setup, monkeypatch)
    body = payload(listing(client, path))
    if problem == "empty": body["items"] = []
    elif problem == "duplicate": body["items"] = [body["items"][0], body["items"][0]]
    elif problem == "over_limit": body["items"] = [{**body["items"][0], "segment_id": f"id{i}"} for i in range(26)]
    elif problem == "stale_item": body["items"][-1]["revision"] = 99
    elif problem == "stale_active": body["segment_revisions"] = {}
    elif problem == "wrong_event": body["items"][-1]["deletion_event_id"] = str(uuid4())
    else: body["items"][-1]["text"] = "forged"
    before = app.state.review.repo.snapshot(run)
    history = client.get(path + "/history", headers=OWNER).json()
    response = client.post(path + "/restore-batch", headers=OWNER, json=body)
    assert response.status_code in {409, 422}
    assert app.state.review.repo.snapshot(run) == before
    assert client.get(path + "/history", headers=OWNER).json() == history


def test_overlap_between_selected_items_is_all_or_nothing(setup, monkeypatch):
    client, app, path, _, _, run, _, first, second = two_deleted(setup, monkeypatch)
    # Restore/edit/delete one item to overlap the other deleted interval.
    data = listing(client, path)
    current = restore(client, path, single_payload(data, next(i for i in data["items"] if i["segment"]["id"] == first["id"])))
    actual = next(s for s in current["segments"] if s["id"] == first["id"])
    edit(client, path, actual, text=actual["text"], timing={"start_ms": 1400, "end_ms": 1700})
    from test_review_delete import remove
    current = client.get(path, headers=OWNER).json(); remove(client, path, current, next(s for s in current["segments"] if s["id"] == first["id"]))
    data = listing(client, path)
    assert all(i["can_restore"] for i in data["items"])
    before = app.state.review.repo.snapshot(run)
    response = client.post(path + "/restore-batch", headers=OWNER, json=payload(data))
    assert response.status_code == 409 and "전체" in response.json()["detail"]
    assert app.state.review.repo.snapshot(run) == before


def test_concurrent_batches_and_intervening_target_change_are_atomic(setup, monkeypatch):
    client, app, path, _, _, run, *_ = two_deleted(setup, monkeypatch)
    data = listing(client, path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda body: client.post(path + "/restore-batch", headers=OWNER, json=body).status_code, [payload(data), payload(data)]))
    assert sorted(codes) == [200, 409]
    assert len(client.get(path, headers=OWNER).json()["segments"]) == 3


def test_batch_permissions_and_request_id_reuse(setup, monkeypatch):
    client, _, path, *_ = two_deleted(setup, monkeypatch)
    body = payload(listing(client, path))
    assert client.post(path + "/restore-batch", json=body).status_code == 401
    for headers in [OTHER, ADMIN]: assert client.post(path + "/restore-batch", headers=headers, json=body).status_code == 404
    batch(client, path, body)
    body["items"].reverse()
    assert client.post(path + "/restore-batch", headers=OWNER, json=body).status_code == 409
