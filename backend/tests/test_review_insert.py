import csv
import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.providers.contracts import normalize
from test_review import completed, edit
from test_review_structure import split, split_payload, merge_payload
from test_review_undo import undo
from test_review_redo import redo
from test_uploads import ADMIN, OTHER, OWNER, setup


def payload(transcript, **changes):
    return {"request_id": str(uuid4()), "structure_revision": transcript["structure_revision"],
            "segment_revisions": {s["id"]: s["revision"] for s in transcript["segments"]},
            "text": "  어, 아니야. 3 kg 그대로야.  ", "speaker": "직접 화자", "start_ms": 1000, "end_ms": 1800, **changes}


def add(client, path, transcript, **changes):
    body = payload(transcript, **changes)
    response = client.post(path + "/insert", headers=OWNER, json=body)
    assert response.status_code == 200, response.text
    return response.json()["transcript"], body


def test_insert_persists_manual_provenance_exports_history_restart_and_idempotency(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch)
    original = client.get(path, headers=OWNER).json()
    raw = app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json"
    source = app.state.jobs.storage.folder(job["id"]) / "original.audio"
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in [raw, source]]
    added, body = add(client, path, original)
    new = added["segments"][-1]
    assert len(added["segments"]) == 2 and added["segments"][0] == original["segments"][0]
    assert new["text"] == body["text"] and new["speaker"] == body["speaker"]
    assert new["manually_added"] and new["agreement"] == "HUMAN_ADDED" and new["status"] == "NEEDS_REVIEW"
    assert new["original_text"] == "" and new["candidates"] == [] and new["source_segment_ids"] == []
    assert new["reviewed_by"] is None and new["original_start_ms"] is None and new["timestamp_source"] == "researcher"
    assert client.post(path + "/insert", headers=OWNER, json=body).json()["transcript"] == added
    assert TestClient(create_app(settings)).get(path, headers=OWNER).json() == added
    exported = client.get(path + "/export?format=json", headers=OWNER).json()
    assert len(exported["edits"]) == 1 and exported["edits"][0]["before_segments"] == []
    assert exported["edits"][0]["operation"] == "INSERT" and exported["edits"][0]["before"] is None
    rows = list(csv.DictReader(io.StringIO(client.get(path + "/export?format=csv", headers=OWNER).text.lstrip("\ufeff"))))
    assert rows[-1]["manually_added"] == "True" and rows[-1]["source_segment_ids"] == "[]" and rows[-1]["transcript"] == body["text"]
    assert body["text"] in client.get(path + "/export?format=txt", headers=OWNER).text
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in [raw, source]] == hashes
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1
    saved = edit(client, path, new, text="직접 수정", speaker=new["speaker"])[0]
    assert saved.status_code == 200 and saved.json()["manually_added"]
    assert client.post(path + "/insert", headers=OWNER, json=body).status_code == 409
    current = client.get(path, headers=OWNER).json()
    mixed = client.post(path + "/merge", headers=OWNER, json=merge_payload(current)).json()["transcript"]["segments"][0]
    assert mixed["manually_added"] and mixed["source_segment_ids"] == [original["segments"][0]["id"]]
    assert "직접 수정" not in mixed["original_text"]


def test_insert_undo_redo_empty_sides_and_later_split_merge(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    first = client.get(path, headers=OWNER).json()
    added, _ = add(client, path, first)
    new_id = added["segments"][-1]["id"]
    removed, request = undo(client, path, added)
    assert len(removed["segments"]) == 1 and removed["segments"] == first["segments"]
    assert client.post(path + "/undo", headers=OWNER, json=request).json()["transcript"] == removed
    restored, _ = redo(client, path, removed)
    new = restored["segments"][-1]
    assert new["id"] == new_id and new["revision"] == 3
    divided = split(client, path, split_payload(restored, segment_id=new["id"], revision=3, text_offset=4, split_ms=1400))
    assert all(s["manually_added"] for s in divided["segments"][1:])
    merged = client.post(path + "/merge", headers=OWNER, json=merge_payload({**divided, "segments": divided["segments"][1:]})).json()["transcript"]
    assert merged["segments"][-1]["manually_added"] and merged["segments"][-1]["candidates"] == []
    for _ in range(3): merged, _ = undo(client, path, merged)
    assert merged["segments"] == first["segments"]


@pytest.mark.parametrize("changes", [{"text": " "}, {"speaker": " "}, {"start_ms": -1}, {"end_ms": 1000}, {"end_ms": 2500}, {"start_ms": True}, {"segment_revisions": {"bad": 1}}, {"structure_revision": 50}])
def test_invalid_input_or_stale_snapshot_never_writes(setup, monkeypatch, changes):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    before = client.get(path, headers=OWNER).json()
    response = client.post(path + "/insert", headers=OWNER, json=payload(before, **changes))
    assert response.status_code in {409, 422}
    assert client.get(path, headers=OWNER).json() == before
    assert client.get(path + "/history", headers=OWNER).json()["items"] == []


def test_overlap_and_concurrent_timing_edit_conflict(setup, monkeypatch):
    client, app, path, _, _, _ = completed(setup, monkeypatch)
    before = client.get(path, headers=OWNER).json()
    assert client.post(path + "/insert", headers=OWNER, json=payload(before, start_ms=900)).status_code == 409
    commit = app.state.review.repo.restructure
    def race(*args, **kwargs):
        s = before["segments"][0]
        edit(client, path, s, text=s["text"], speaker=s["speaker"], status=s["status"], timing={"start_ms": 0, "end_ms": 1900})
        return commit(*args, **kwargs)
    monkeypatch.setattr(app.state.review.repo, "restructure", race)
    assert client.post(path + "/insert", headers=OWNER, json=payload(before)).status_code == 409
    assert len(client.get(path, headers=OWNER).json()["segments"]) == 1
    assert len(client.get(path + "/history", headers=OWNER).json()["items"]) == 1


def test_concurrent_insert_has_one_winner_and_permissions_hold(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    before = client.get(path, headers=OWNER).json()
    body = payload(before)
    assert client.post(path + "/insert", json=body).status_code == 401
    for headers in [OTHER, ADMIN]: assert client.post(path + "/insert", headers=headers, json=body).status_code == 404
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda p: client.post(path + "/insert", headers=OWNER, json=p).status_code, [payload(before), payload(before)]))
    assert sorted(codes) == [200, 409]


def spaced(_audio):
    raw = {"success": True, "result": {"text": "가나다라마바 두번째", "segments": [
        {"text": "가나다라마바", "start": 0, "end": 0.4}, {"text": "두번째", "start": 1.2, "end": 1.8}]}}
    return raw, normalize("cloudflare", "test", raw)


def test_middle_insert_and_neighbor_splits_keep_list_order(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch, spaced)
    original = client.get(path, headers=OWNER).json()
    current, _ = add(client, path, original, text="추가 하나", start_ms=500, end_ms=700)
    inserted_id = current["segments"][1]["id"]
    current, _ = add(client, path, current, text="추가 둘", start_ms=800, end_ms=1100)
    second_id = current["segments"][2]["id"]
    divided = split(client, path, split_payload(current, text_offset=2, split_ms=200))
    assert [s["id"] for s in divided["segments"]][2:4] == [inserted_id, second_id]
    manual = divided["segments"][2]
    divided = split(client, path, split_payload(divided, segment_id=manual["id"], revision=1, text_offset=2, split_ms=600))
    assert divided["segments"][-2]["id"] == second_id
    keys = [s["order_key"] for s in divided["segments"]]
    assert keys == sorted(keys) and len({tuple(k) for k in keys}) == len(keys)


def test_before_first_insert(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch, spaced)
    current = client.get(path, headers=OWNER).json()
    s = current["segments"][0]
    edit(client, path, s, text=s["text"], speaker=s["speaker"], status=s["status"], timing={"start_ms": 500, "end_ms": 800})
    current = client.get(path, headers=OWNER).json()
    added, _ = add(client, path, current, start_ms=0, end_ms=300)
    assert added["segments"][0]["manually_added"] and added["segments"][0]["order_key"] < current["segments"][0]["order_key"]


def test_insert_without_asr_segments_undo_redo_and_existing_operation_limit(setup, monkeypatch):
    def empty(_audio):
        raw = {"success": True, "result": {"text": "", "segments": []}}
        return raw, normalize("cloudflare", "test", raw)
    client, app, path, _, _, run = completed(setup, monkeypatch, empty)
    first = client.get(path, headers=OWNER).json()
    assert first["segments"] == []
    added, _ = add(client, path, first)
    removed, _ = undo(client, path, added)
    assert removed["segments"] == []
    restored, _ = redo(client, path, removed)
    assert restored["segments"][0]["manually_added"]
    repo = app.state.review.repo
    with repo.repo.lock:
        data = repo.repo.read(); repo.records(data, run)["structure"]["forward_operations"] = 200; repo.repo.write(data)
    assert client.post(path + "/insert", headers=OWNER, json=payload(restored, start_ms=0, end_ms=500)).status_code == 422


def test_later_edit_blocks_removing_manual_utterance(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    added, _ = add(client, path, client.get(path, headers=OWNER).json())
    edit(client, path, added["segments"][-1], text="추가 이후 수정")
    current = client.get(path, headers=OWNER).json()
    assert not current["structure_undo"]["can_undo"]
    from test_review_undo import undo_payload
    assert client.post(path + "/undo", headers=OWNER, json=undo_payload(added)).status_code == 409
