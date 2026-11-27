from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_review import completed, edit
from test_review_structure import split, split_payload, merge_payload, three_parts
from test_review_undo import undo
from test_uploads import ADMIN, OTHER, OWNER, setup


def redo_payload(transcript, **changes):
    return {"request_id": str(uuid4()), "structure_revision": transcript["structure_revision"],
            "target_event_id": transcript["structure_redo"]["event_id"], **changes}


def redo(client, path, transcript):
    payload = redo_payload(transcript)
    response = client.post(path + "/redo", headers=OWNER, json=payload)
    assert response.status_code == 200, response.text
    return response.json()["transcript"], payload


def assert_content(actual, expected):
    assert len(actual["segments"]) == len(expected["segments"])
    for new, old in zip(actual["segments"], expected["segments"]):
        for key in ["id", "text", "speaker", "start_ms", "end_ms", "status", "reviewed_by", "order_key", "source_segment_ids"]:
            assert new[key] == old[key], key
        assert new["revision"] >= old["revision"]


def test_split_merge_redo_sequence_preserves_ids_history_and_restart(setup, monkeypatch):
    client, app, path, settings, _, run = completed(setup, monkeypatch)
    original = client.get(path, headers=OWNER).json()
    assert original["structure_redo"] is None
    divided = split(client, path, split_payload(original))
    merged = client.post(path + "/merge", headers=OWNER, json=merge_payload(divided)).json()["transcript"]
    once, _ = undo(client, path, merged)
    twice, _ = undo(client, path, once)
    assert twice["structure_redo"]["operation"] == "SPLIT"
    replayed, request = redo(client, path, twice)
    assert_content(replayed, divided)
    assert replayed["structure_redo"]["can_redo"] and replayed["structure_redo"]["operation"] == "MERGE"
    assert client.post(path + "/redo", headers=OWNER, json=request).json()["transcript"] == replayed
    final, _ = redo(client, path, replayed)
    assert_content(final, merged)
    assert final["structure_revision"] == 6 and final["structure_redo"] is None
    assert TestClient(create_app(settings)).get(path, headers=OWNER).json() == final
    history = client.get(path + "/export?format=json", headers=OWNER).json()["edits"]
    assert len(history) == 6 and len([e for e in history if e.get("operation") == "REDO"]) == 2
    assert {e["redo_of_operation"] for e in history if e.get("operation") == "REDO"} == {"SPLIT", "MERGE"}
    # Replayed operations can themselves be undone, repeatedly, with monotonic revisions.
    for _ in range(2):
        final, _ = undo(client, path, final)
    assert_content(final, original)
    assert final["segments"][0]["revision"] > twice["segments"][0]["revision"]
    assert app.state.transcription.repo.get(run["project_id"], run["job_id"], run["id"])["external_asr_calls"] == 1


def test_disjoint_redo_rebases_interleaved_guards(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch, three_parts)
    first = client.get(path, headers=OWNER).json()
    a = split(client, path, split_payload(first, text_offset=1, split_ms=250))
    b = split(client, path, split_payload(a, segment_id=first["segments"][1]["id"], revision=1, text_offset=1, split_ms=750))
    last = client.post(path + "/merge", headers=OWNER, json=merge_payload(b)).json()["transcript"]
    current = last
    for _ in range(3):
        current, _ = undo(client, path, current)
    for _ in range(3):
        assert current["structure_redo"]["can_redo"]
        current, _ = redo(client, path, current)
    assert_content(current, last)


@pytest.mark.parametrize("changes", [{"text": "이후 수정"}, {"speaker": "다른 화자"}, {"status": "REVIEWED"}, {"timing": {"start_ms": 100, "end_ms": 800}}])
def test_redo_blocks_later_target_edits(setup, monkeypatch, changes):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    divided = split(client, path, split_payload(client.get(path, headers=OWNER).json()))
    restored, _ = undo(client, path, divided)
    segment = restored["segments"][0]
    payload = {"text": segment["text"], "speaker": segment["speaker"], "status": segment["status"], **changes}
    assert edit(client, path, segment, **payload)[0].status_code == 200
    current = client.get(path, headers=OWNER).json()
    assert not current["structure_redo"]["can_redo"]
    assert client.post(path + "/redo", headers=OWNER, json=redo_payload(restored)).status_code == 409
    assert client.get(path, headers=OWNER).json() == current


def test_new_structure_clears_redo_but_unrelated_edit_does_not(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch, three_parts)
    first = client.get(path, headers=OWNER).json()
    divided = split(client, path, split_payload(first, text_offset=1, split_ms=250))
    restored, _ = undo(client, path, divided)
    assert edit(client, path, restored["segments"][-1], text="무관한 수정 유지")[0].status_code == 200
    replayed, _ = redo(client, path, client.get(path, headers=OWNER).json())
    assert replayed["segments"][-1]["text"] == "무관한 수정 유지"
    again, _ = undo(client, path, replayed)
    old = redo_payload(again)
    fresh = split(client, path, split_payload(again, text_offset=1, split_ms=250))
    assert fresh["structure_redo"] is None
    assert client.post(path + "/redo", headers=OWNER, json={**old, "structure_revision": fresh["structure_revision"]}).status_code == 409


def test_legacy_undo_tail_is_read_only_and_redoable(setup, monkeypatch):
    client, app, path, _, _, run = completed(setup, monkeypatch)
    divided = split(client, path, split_payload(client.get(path, headers=OWNER).json()))
    restored, _ = undo(client, path, divided)
    repo = app.state.review.repo
    with repo.repo.lock:
        data = repo.repo.read(); repo.records(data, run)["structure"].pop("redo_stack"); repo.repo.write(data)
    baseline = repo.repo.read()
    current = client.get(path, headers=OWNER).json()
    assert current["structure_redo"]["can_redo"] and repo.repo.read() == baseline
    replayed, _ = redo(client, path, current)
    assert_content(replayed, divided)


def test_concurrent_redo_and_read_commit_race_preserve_edits(setup, monkeypatch):
    client, app, path, _, _, _ = completed(setup, monkeypatch)
    divided = split(client, path, split_payload(client.get(path, headers=OWNER).json()))
    restored, _ = undo(client, path, divided)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda payload: client.post(path + "/redo", headers=OWNER, json=payload).status_code,
                              [redo_payload(restored), redo_payload(restored)]))
    assert sorted(codes) == [200, 409]
    again, _ = undo(client, path, client.get(path, headers=OWNER).json())
    real = app.state.review.repo.redo
    def race(*args, **kwargs):
        edit(client, path, again["segments"][0], text="경합 수정 보존")
        return real(*args, **kwargs)
    monkeypatch.setattr(app.state.review.repo, "redo", race)
    assert client.post(path + "/redo", headers=OWNER, json=redo_payload(again)).status_code == 409
    assert client.get(path, headers=OWNER).json()["segments"][0]["text"] == "경합 수정 보존"


def test_redo_permissions_cap_stale_order_and_reused_uuid(setup, monkeypatch):
    client, app, path, _, _, run = completed(setup, monkeypatch)
    divided = split(client, path, split_payload(client.get(path, headers=OWNER).json()))
    merged = client.post(path + "/merge", headers=OWNER, json=merge_payload(divided)).json()["transcript"]
    once, _ = undo(client, path, merged)
    twice, undo_request = undo(client, path, once)
    payload = redo_payload(twice)
    assert client.post(path + "/redo", json=payload).status_code == 401
    for headers in [ADMIN, OTHER]:
        assert client.post(path + "/redo", headers=headers, json=payload).status_code == 404
    assert client.post(path + "/redo", headers=OWNER, json={**payload, "target_event_id": once["structure_redo"]["event_id"]}).status_code == 409
    assert client.post(path + "/redo", headers=OWNER, json={**payload, "request_id": undo_request["request_id"]}).status_code == 409
    assert client.post(path + "/redo", headers=OWNER, json={**payload, "structure_revision": True}).status_code == 422
    repo = app.state.review.repo
    with repo.repo.lock:
        data = repo.repo.read(); repo.records(data, run)["structure"]["forward_operations"] = 200; repo.repo.write(data)
    current, _ = redo(client, path, twice)
    current, _ = redo(client, path, current)
    assert repo.snapshot(run)[0]["forward_operations"] == 200
    current, _ = undo(client, path, current)
    assert current["structure_redo"]["can_redo"]
