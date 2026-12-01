from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import csv
import io
import json
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.schemas.models import User
from app.schemas.science_terms import CatalogImport
from test_review import completed, edit
from test_uploads import ADMIN, OTHER, OWNER, setup

BASE = "/api/v1/admin/science-terms"
SOURCE = {"title": "합성 용어 검증 자료", "url": "https://example.invalid/synthetic", "version": "test-1", "usagePermission": "자동 테스트용 합성 용어, 공식 교육과정 아님", "rightsConfirmed": True}


def payload(terms=None, **extra):
    return {"file_name": "synthetic.json", "file_text": json.dumps({"terms": terms if terms is not None else [{"term": "질량", "subjectArea": "합성"}, {"term": "kg"}]}, ensure_ascii=False), "source": deepcopy(SOURCE), **extra}


def prepared(client, data=None):
    data = data or payload()
    response = client.post(BASE+"/preview", headers=ADMIN, json=data)
    assert response.status_code == 200, response.text
    preview = response.json()
    return {**data, "request_id": str(uuid4()), **{k: preview[k] for k in ("expected_revision", "preview_sha256", "preview_token")}}


def imported(client, data=None):
    data = prepared(client, data)
    response = client.post(BASE+"/import", headers=ADMIN, json=data)
    assert response.status_code == 200, response.text
    return data, response.json()


def test_empty_approved_catalog_no_fabricated_official_terms_and_permissions(setup):
    client, app, *_ = setup
    assert client.get("/api/v1/science-terms").status_code == 401
    empty = client.get("/api/v1/science-terms", headers=OWNER).json()
    assert empty["revision"] == 0 and empty["source"] is None and empty["terms"] == []
    assert "science_catalog" not in app.state.repo.read()
    for headers in (OWNER, OTHER):
        assert client.post(BASE+"/preview", headers=headers, json=payload()).status_code == 403
        assert client.get(BASE+"/history", headers=headers).status_code == 403
        assert client.get(BASE+"/export", headers=headers).status_code == 403


def test_preview_is_no_catalog_write_then_atomic_import_restart_and_export_roundtrip(setup):
    client, app, _, settings = setup
    body = prepared(client)
    assert "science_catalog" not in app.state.repo.read()
    receipt = client.post(BASE+"/import", headers=ADMIN, json=body)
    assert receipt.status_code == 200
    saved = client.get("/api/v1/science-terms", headers=OWNER).json()
    assert saved["revision"] == 1 and saved["source"] == SOURCE and saved["term_count"] == 2
    assert len(saved["content_sha256"]) == 64
    restarted = TestClient(create_app(settings))
    assert restarted.get("/api/v1/science-terms", headers=OWNER).json() == saved
    assert restarted.post(BASE+"/import", headers=ADMIN, json=body).json() == receipt.json()
    exported = restarted.get(BASE+"/export?format=json", headers=ADMIN)
    assert exported.status_code == 200 and exported.headers["cache-control"] == "no-store"
    roundtrip = prepared(restarted, payload(file_text=exported.text))
    assert roundtrip["preview_sha256"] == body["preview_sha256"]


def test_csv_bom_related_terms_case_and_formula_safe_export(setup):
    client, *_ = setup
    stream = io.StringIO(); writer = csv.writer(stream)
    writer.writerow(["term", "relatedTerms", "grade"])
    writer.writerow(["=합성", "질량;속도", "7"])
    writer.writerow(["Kg", '["kg"]', "8"])
    imported(client, payload(file_name="SYNTHETIC.CSV", file_text="\ufeff"+stream.getvalue()))
    saved = client.get("/api/v1/science-terms", headers=OWNER).json()
    assert saved["terms"][0]["term"] == "=합성" and saved["terms"][0]["relatedTerms"] == ["질량", "속도"]
    text = client.get(BASE+"/export?format=csv", headers=ADMIN).text
    assert text.startswith("\ufeff") and "'=합성" in text and "Kg" in text


@pytest.mark.parametrize("changes", [
    {"file_name": "../terms.csv"}, {"file_name": "x.exe"}, {"file_text": "["},
    {"file_text": '{"terms":[]}'}, {"file_text": '{"secret":"x","terms":[{"term":"x"}]}'},
    {"file_text": 'term,term\na,b'}, {"file_text": 'term,unknown\na,b'},
    {"file_text": '{"terms":[{"term":"x"},{"term":"x"}]}'},
    {"file_text": '{"terms":[{"term":" "}]}'}, {"file_text": '{"terms":[{"term":"x","relatedTerms":"no"}]}'},
])
def test_invalid_files_do_not_create_partial_catalog(setup, changes):
    client, app, *_ = setup
    assert client.post(BASE+"/preview", headers=ADMIN, json=payload(**changes)).status_code == 422
    assert "science_catalog" not in app.state.repo.read()


@pytest.mark.parametrize("field,value", [("title", " "), ("version", ""), ("usagePermission", ""), ("rightsConfirmed", False), ("rightsConfirmed", 1), ("url", "javascript:alert(1)"), ("url", "https://secret@example.invalid")])
def test_source_and_use_permission_are_required(setup, field, value):
    client, *_ = setup
    data = payload(); data["source"][field] = value
    assert client.post(BASE+"/preview", headers=ADMIN, json=data).status_code == 422


def test_limits_and_corrupted_unicode_are_rejected_without_catalog(setup):
    client, app, *_ = setup
    for data in [payload([{"term": str(i)} for i in range(501)]), payload([{"term": "x"*81}]), payload(file_text="\ufffd"), payload(file_text="x"*524289), payload(file_text="\ud800")]:
        response = client.post(BASE+"/preview", headers={**ADMIN, "Content-Type": "application/json"}, content=json.dumps(data, ensure_ascii=True))
        assert response.status_code == 422
        assert all("input" not in e for e in response.json()["detail"]) if isinstance(response.json()["detail"], list) else True
    assert "science_catalog" not in app.state.repo.read()


def test_preview_receipt_content_and_expected_revision_are_checked(setup):
    client, *_ = setup
    body = prepared(client)
    for change in [{"preview_token": "0"*64}, {"expected_revision": 1}, {"file_text": '{"terms":[{"term":"different"}]}'}]:
        assert client.post(BASE+"/import", headers=ADMIN, json={**body, **change}).status_code == 409
    assert client.post(BASE+"/import", headers=OWNER, json=body).status_code == 403
    assert client.get("/api/v1/science-terms", headers=OWNER).json()["revision"] == 0


def test_concurrent_imports_one_wins_and_replay_does_not_rewind_head(setup):
    client, _, _, settings = setup
    left = prepared(client); right = prepared(client, payload([{"term": "속도"}]))
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda body: client.post(BASE+"/import", headers=ADMIN, json=body), [left, right]))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = left if results[0].status_code == 200 else right
    imported(client, payload([{"term": "새 자료"}]))
    restarted = TestClient(create_app(settings))
    assert restarted.post(BASE+"/import", headers=ADMIN, json=winner).json()["revision"] == 1
    assert restarted.get("/api/v1/science-terms", headers=OWNER).json()["terms"][0]["term"] == "새 자료"
    assert restarted.post(BASE+"/import", headers=ADMIN, json={**winner, "file_text": '{"terms":[{"term":"위조"}]}'}).status_code == 409


def test_history_version_detail_and_restore_create_new_version_without_deleting_old(setup):
    client, _, _, settings = setup
    _, first = imported(client)
    imported(client, payload([{"term": "새 용어"}]))
    history = client.get(BASE+"/history?limit=1", headers=ADMIN).json()
    assert history["items"][0]["revision"] == 2 and history["next_offset"] == 1
    old = client.get(BASE+"/versions/"+first["version_id"], headers=ADMIN).json()
    restore = {"request_id": str(uuid4()), "expected_revision": 2, "version_id": first["version_id"]}
    saved = client.post(BASE+"/restore", headers=ADMIN, json=restore)
    assert saved.status_code == 200 and saved.json()["revision"] == 3
    assert client.post(BASE+"/restore", headers=ADMIN, json=restore).json() == saved.json()
    current = TestClient(create_app(settings)).get("/api/v1/science-terms", headers=OWNER).json()
    assert current["terms"] == old["terms"] and current["content_sha256"] == old["content_sha256"]
    assert current["operation"] == "RESTORE" and current["restored_from"] == first["version_id"]
    assert client.get(BASE+"/versions/"+first["version_id"], headers=ADMIN).json() == old


def test_transaction_rechecks_admin(setup):
    client, app, *_ = setup
    body = prepared(client)
    user = User(**client.get("/api/v1/me", headers=ADMIN).json())
    with app.state.repo.lock:
        data = app.state.repo.read(); data["users"][user.uid]["role"] = "pending"; data["users"][user.uid]["approved"] = False; app.state.repo.write(data)
    with pytest.raises(Exception) as error: app.state.science_catalog.commit(CatalogImport(**body), user)
    assert error.value.status_code == 403
    assert "science_catalog" not in app.state.repo.read()


def test_corrupted_historical_version_cannot_be_restored_or_exported(setup):
    client, app, *_ = setup
    _, first = imported(client)
    imported(client, payload([{"term": "새 자료"}]))
    with app.state.repo.lock:
        data = app.state.repo.read()
        data["science_catalog"]["versions"][first["version_id"]]["terms"][0]["term"] = "위조"
        app.state.repo.write(data)
    assert client.get(BASE+"/versions/"+first["version_id"], headers=ADMIN).status_code == 409
    assert client.get(BASE+"/export?version_id="+first["version_id"], headers=ADMIN).status_code == 409
    assert client.post(BASE+"/restore", headers=ADMIN, json={"request_id": str(uuid4()), "expected_revision": 2, "version_id": first["version_id"]}).status_code == 409
    assert client.get("/api/v1/science-terms", headers=OWNER).json()["revision"] == 2


def test_matching_all_saved_active_states_offsets_and_no_review_writes(setup, monkeypatch):
    client, app, path, _, _, run = completed(setup, monkeypatch)
    s = client.get(path, headers=OWNER).json()["segments"][0]
    assert edit(client, path, s, text="😀 질량 질량은 3 kg. K g", status="UNRESOLVED")[0].status_code == 200
    imported(client)
    before = client.get(path, headers=OWNER).json(); history = client.get(path+"/history", headers=OWNER).json(); records = app.state.review.repo.snapshot(run)
    response = client.post(path+"/science-terms", headers=OWNER, json={"limit": 1})
    assert response.status_code == 200, response.text
    data = response.json(); assert data["total"] == 2 and data["next_offset"] == 1
    row = data["items"][0]
    assert row["entry"]["term"] == "질량" and row["saved_occurrences"] == 2 and row["original_occurrences"] == 0
    assert row["spans"] == [{"start": 3, "end": 5}, {"start": 6, "end": 8}]
    assert row["status"] == "UNRESOLVED" and data["catalog"]["revision"] == 1
    second = client.post(path+"/science-terms", headers=OWNER, json={"offset": 1, "limit": 1}).json()
    assert second["items"][0]["entry"]["term"] == "kg" and second["items"][0]["original_occurrences"] == 1
    assert client.post(path+"/science-terms", headers=OTHER, json={}).status_code == 404
    assert client.post(path+"/science-terms", headers=ADMIN, json={}).status_code == 404
    assert client.get(path, headers=OWNER).json() == before and client.get(path+"/history", headers=OWNER).json() == history
    assert app.state.review.repo.snapshot(run) == records


def test_empty_catalog_match_and_query_validation(setup, monkeypatch):
    client, _, path, *_ = completed(setup, monkeypatch)
    data = client.post(path+"/science-terms", headers=OWNER, json={}).json()
    assert data["catalog"]["revision"] == 0 and data["items"] == data["matched_terms"] == []
    assert client.post(path+"/science-terms", headers=OWNER, json={"limit": 1000}).status_code == 422
    assert client.post(path+"/science-terms", headers=OWNER, json={"text": "forged"}).status_code == 422


def test_related_and_normalized_terms_are_not_automatic_aliases(setup, monkeypatch):
    client, _, path, *_ = completed(setup, monkeypatch)
    imported(client, payload([{"term": "없는 표기", "normalizedTerm": "kg", "relatedTerms": ["kg"]}]))
    assert client.post(path+"/science-terms", headers=OWNER, json={}).json()["total"] == 0


def test_version_limit_and_stale_preview_after_restart_require_manual_repreview(setup):
    client, app, _, settings = setup
    body = prepared(client)
    assert TestClient(create_app(settings)).post(BASE+"/import", headers=ADMIN, json=body).status_code == 409
    imported(client)
    with app.state.repo.lock:
        data = app.state.repo.read()
        head = data["science_catalog"]["head"]
        head["revision"] = 200
        data["science_catalog"]["versions"][head["version_id"]]["revision"] = 200
        app.state.repo.write(data)
    capped = prepared(client)
    assert client.post(BASE+"/import", headers=ADMIN, json=capped).status_code == 409
    assert client.get("/api/v1/science-terms", headers=OWNER).json()["revision"] == 200
