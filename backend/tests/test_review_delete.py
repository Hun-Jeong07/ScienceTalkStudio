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
from test_review_insert import add
from test_review_structure import split, split_payload, merge_payload
from test_review_undo import undo
from test_review_redo import redo, assert_content
from test_uploads import ADMIN, OTHER, OWNER, setup


def payload(transcript, segment=None, **changes):
    segment = segment or next(s for s in transcript["segments"] if s.get("manually_added"))
    return {"request_id": str(uuid4()), "structure_revision": transcript["structure_revision"],
            "segment_id": segment["id"], "revision": segment["revision"], **changes}


def remove(client, path, transcript, segment=None):
    body = payload(transcript, segment)
    response = client.post(path + "/delete", headers=OWNER, json=body)
    assert response.status_code == 200, response.text
    return response.json()["transcript"], body


def test_delete_edited_reviewed_manual_persists_exports_and_restores_exact_content(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch)
    original = client.get(path, headers=OWNER).json()
    current, _ = add(client, path, original)
    target = current["segments"][-1]
    response, _ = edit(client, path, target, text="  아니, 3 kg이야.  ", speaker="수정 화자",
                       timing={"start_ms": 1100, "end_ms": 1700})
    assert response.status_code == 200
    target = response.json()
    current = client.get(path, headers=OWNER).json()
    paths = [app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json", app.state.jobs.storage.folder(job["id"]) / "original.audio"]
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    history = client.get(path + "/history", headers=OWNER).json()["items"]
    deleted, body = remove(client, path, current)
    assert deleted["segments"] == original["segments"]
    assert client.post(path + "/delete", headers=OWNER, json=body).json()["transcript"] == deleted
    assert TestClient(create_app(settings)).get(path, headers=OWNER).json() == deleted
    exported = client.get(path + "/export?format=json", headers=OWNER).json()
    event = next(e for e in exported["edits"] if e.get("operation") == "DELETE")
    assert event["before"]["text"] == target["text"] and event["after"] is None and event["after_segments"] == []
    for old in history: assert old in exported["edits"]
    assert target["text"] not in client.get(path + "/export?format=txt", headers=OWNER).text
    rows = list(csv.DictReader(io.StringIO(client.get(path + "/export?format=csv", headers=OWNER).text.lstrip("\ufeff"))))
    assert [r["segment_id"] for r in rows] == [s["id"] for s in original["segments"]]
    records = app.state.review.repo.segments(run)
    assert not records[target["id"]]["active"] and records[target["id"]]["revision"] == target["revision"] + 1
    assert client.patch(path + "/segments/" + target["id"], headers=OWNER,
                        json={"request_id": str(uuid4()), "revision": target["revision"] + 1, "text": "changed", "speaker": "A", "status": "NEEDS_REVIEW"}).status_code == 409
    restored, _ = undo(client, path, deleted)
    assert_content(restored, current)
    assert restored["segments"][-1]["revision"] == target["revision"] + 2
    assert restored["segments"][-1]["reviewed_by"] == target["reviewed_by"]
    deleted_again, _ = redo(client, path, restored)
    assert deleted_again["segments"] == original["segments"]
    assert TestClient(create_app(settings)).get(path, headers=OWNER).json() == deleted_again
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths] == hashes
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1


def test_remove_nonlatest_manual_and_stable_neighbor_on_retry(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    original = client.get(path, headers=OWNER).json()
    current, _ = add(client, path, original, start_ms=1000, end_ms=1300)
    target = current["segments"][-1]
    current, _ = add(client, path, current, text="나중 발화", start_ms=1500, end_ms=1800)
    body = payload(current, target)
    deleted = client.post(path + "/delete", headers=OWNER, json=body)
    assert deleted.status_code == 200
    assert deleted.json()["selected_segment_id"] == current["segments"][-1]["id"]
    assert client.post(path + "/delete", headers=OWNER, json=body).json() == deleted.json()
    assert deleted.json()["transcript"]["segments"] == [current["segments"][0], current["segments"][-1]]


@pytest.mark.parametrize("changes", [{"revision": 9}, {"revision": True}, {"structure_revision": 0},
                                     {"segment_id": "missing"}, {"segment_id": "../bad"}, {"manually_added": True}])
def test_invalid_or_stale_delete_never_writes(setup, monkeypatch, changes):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    current, _ = add(client, path, client.get(path, headers=OWNER).json())
    history = client.get(path + "/history", headers=OWNER).json()
    response = client.post(path + "/delete", headers=OWNER, json=payload(current, **changes))
    assert response.status_code in {409, 422}
    assert client.get(path, headers=OWNER).json() == current
    assert client.get(path + "/history", headers=OWNER).json() == history


def test_asr_and_mixed_manual_asr_deletion_are_rejected(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    original = client.get(path, headers=OWNER).json()
    assert client.post(path + "/delete", headers=OWNER, json=payload(original, original["segments"][0])).status_code == 422
    current, _ = add(client, path, original)
    mixed = client.post(path + "/merge", headers=OWNER, json=merge_payload(current)).json()["transcript"]
    assert mixed["segments"][0]["manually_added"]
    assert client.post(path + "/delete", headers=OWNER, json=payload(mixed)).status_code == 422
    assert client.get(path, headers=OWNER).json() == mixed


def test_concurrent_delete_and_intervening_target_edit(setup, monkeypatch):
    client, app, path, _, _, _ = completed(setup, monkeypatch)
    current, _ = add(client, path, client.get(path, headers=OWNER).json())
    commit = app.state.review.repo.restructure
    def race(*args, **kwargs):
        response, _ = edit(client, path, current["segments"][-1], text="동시 수정 보존")
        assert response.status_code == 200
        return commit(*args, **kwargs)
    monkeypatch.setattr(app.state.review.repo, "restructure", race)
    assert client.post(path + "/delete", headers=OWNER, json=payload(current)).status_code == 409
    monkeypatch.setattr(app.state.review.repo, "restructure", commit)
    current = client.get(path, headers=OWNER).json()
    assert current["segments"][-1]["text"] == "동시 수정 보존"
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda b: client.post(path + "/delete", headers=OWNER, json=b).status_code, [payload(current), payload(current)]))
    assert sorted(codes) == [200, 409]


def test_delete_undo_redo_stacks_and_new_branch(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    original = client.get(path, headers=OWNER).json()
    current, _ = add(client, path, original)
    deleted, body = remove(client, path, current)
    restored, _ = undo(client, path, deleted)
    assert client.post(path + "/delete", headers=OWNER, json=body).status_code == 409
    no_manual, _ = undo(client, path, restored)
    assert no_manual["segments"] == original["segments"]
    readded, _ = redo(client, path, no_manual)
    deleted_again, _ = redo(client, path, readded)
    assert deleted_again["segments"] == original["segments"]
    restored, _ = undo(client, path, deleted_again)
    branched, _ = remove(client, path, restored)
    assert branched["structure_redo"] is None and branched["structure_undo"]["operation"] == "DELETE"


def test_delete_only_manual_in_empty_asr_and_restore_without_selection(setup, monkeypatch):
    def empty(_):
        raw = {"success": True, "result": {"text": "", "segments": []}}
        return raw, normalize("cloudflare", "test", raw)
    client, _, path, _, _, _ = completed(setup, monkeypatch, empty)
    current, _ = add(client, path, client.get(path, headers=OWNER).json())
    body = payload(current)
    deleted = client.post(path + "/delete", headers=OWNER, json=body).json()
    assert deleted["selected_segment_id"] == "" and deleted["transcript"]["segments"] == []
    restored, _ = undo(client, path, deleted["transcript"])
    assert restored["segments"][0]["id"] == current["segments"][0]["id"]
    assert restored["segments"][0]["revision"] == 3


def test_pure_manual_split_merge_can_be_deleted_and_restored(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    current, _ = add(client, path, client.get(path, headers=OWNER).json())
    target = current["segments"][-1]
    divided = split(client, path, split_payload(current, segment_id=target["id"], revision=1, text_offset=4, split_ms=1400))
    removed, _ = remove(client, path, divided, divided["segments"][-1])
    restored, _ = undo(client, path, removed)
    merged = client.post(path + "/merge", headers=OWNER, json=merge_payload({**restored, "segments": restored["segments"][1:]})).json()["transcript"]
    removed, _ = remove(client, path, merged)
    assert len(removed["segments"]) == 1
    restored, _ = undo(client, path, removed)
    assert restored["segments"][-1]["source_segment_ids"] == [] and restored["segments"][-1]["candidates"] == []


def test_permissions_archive_and_forward_limit_keep_history(setup, monkeypatch):
    client, app, path, _, job, run = completed(setup, monkeypatch)
    current, _ = add(client, path, client.get(path, headers=OWNER).json())
    body = payload(current)
    assert client.post(path + "/delete", json=body).status_code == 401
    for headers in [OTHER, ADMIN]: assert client.post(path + "/delete", headers=headers, json=body).status_code == 404
    profile = client.get("/api/v1/me", headers=OTHER).json()
    project = f"/api/v1/projects/{job['project_id']}"
    assert client.post(project + "/collaborators", headers=OWNER, json={"email": profile["email"], "revision": 1}).status_code == 200
    assert client.post(path + "/delete", headers=OTHER, json=body).status_code == 404
    assert client.request("DELETE", project, headers=OWNER, json={"revision": 2}).status_code == 200
    assert client.post(path + "/delete", headers=OWNER, json=body).status_code == 409
    client.post(project + "/restore", headers=OWNER, json={"revision": 3})
    repo = app.state.review.repo
    with repo.repo.lock:
        data = repo.repo.read(); repo.records(data, run)["structure"]["forward_operations"] = 200; repo.repo.write(data)
    assert client.post(path + "/delete", headers=OWNER, json=body).status_code == 422
    restored, _ = undo(client, path, current)
    assert len(restored["segments"]) == 1
