import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.contracts import normalize
from app.services import term_statistics as terms
from test_review import completed, edit
from test_uploads import ADMIN, OTHER, OWNER, setup


def fake_many(audio):
    texts = ["질량 질량 에너지", "질량 속도", "제외할 검토 전 발화", "제외할 미해결 발화", "빈 검토본"]
    raw = {"success": True, "result": {"text": " ".join(texts), "segments": [
        {"text": text, "start": i * .2, "end": (i + 1) * .2} for i, text in enumerate(texts)]}}
    return raw, normalize("cloudflare", "@cf/openai/whisper-large-v3-turbo", raw)


@pytest.fixture
def reviewed(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch, fake_many)
    original = client.get(path, headers=OWNER).json()
    for index, (status, text, speaker) in enumerate([
        ("REVIEWED", "  질량 질량 에너지  ", "화자 A"),
        ("REVIEWED", "질량 속도", "화자 B"),
        ("NEEDS_REVIEW", "검토전만", "화자 A"),
        ("UNRESOLVED", "미해결만", "화자 B"),
        ("REVIEWED", "  ", "화자 C"),
    ]):
        response, _ = edit(client, path, original["segments"][index], status=status, text=text, speaker=speaker)
        assert response.status_code == 200, response.text
    return client, app, path, settings, job, run


def test_actual_kiwi_saved_reviewed_scope_speaker_rates_and_no_writes(reviewed):
    client, app, path, settings, job, run = reviewed
    before = client.get(path, headers=OWNER).json()
    history = client.get(path + "/history", headers=OWNER).json()
    raw = app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json"
    raw_hash = hashlib.sha256(raw.read_bytes()).hexdigest()
    response = client.post(path + "/term-statistics", headers=OWNER, json={})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["engine"]["name"] == "Kiwi" and result["engine"]["used"]
    assert result["engine"]["version"] == "0.25.1" and result["engine"]["model_type"] == "cong"
    assert result["counts"] == {"active": 5, "analyzed": 2, "needs_review": 1, "unresolved": 1, "empty_reviewed": 1}
    assert result["included_tokens"] == 5 and result["unique_terms"] == 3
    mass = next(t for t in result["terms"] if t["term"] == "질량")
    assert mass == {"term": "질량", "pos": "NNG", "count": 3, "segment_count": 2, "per_1000": 600}
    a, b = result["speakers"]
    assert a["speaker"] == "화자 A" and a["included_tokens"] == 3
    assert a["terms"][0]["count"] == 2 and a["terms"][0]["per_1000"] == 666.667
    assert b["speaker"] == "화자 B" and b["included_tokens"] == 2
    assert next(t for t in b["terms"] if t["term"] == "질량")["per_1000"] == 500
    assert result["segment_revisions"] == {s["id"]: s["revision"] for s in before["segments"]}
    assert result["reviewed_segment_ids"] == [s["id"] for s in before["segments"][:2]]
    assert result["source_sha256"] == before["source"]["source_sha256"]
    assert result["result_sha256"] == before["source"]["result_sha256"]
    assert result["scope"] == "server_saved_reviewed_active" and result["complete"]
    assert client.get(path, headers=OWNER).json() == before
    assert client.get(path + "/history", headers=OWNER).json() == history
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == raw_hash
    restarted = TestClient(create_app(settings))
    assert restarted.post(path + "/term-statistics", headers=OWNER, json={}).json() == result
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1


def test_empty_cohort_does_not_load_model(setup, monkeypatch):
    client, _, path, *_ = completed(setup, monkeypatch)
    monkeypatch.setattr(terms, "tokenizer", lambda: pytest.fail("no model needed"))
    result = client.post(path + "/term-statistics", headers=OWNER, json={}).json()
    assert not result["engine"]["used"] and result["counts"]["analyzed"] == 0
    assert result["included_tokens"] == 0 and result["terms"] == result["speakers"] == []


def test_options_filters_real_tokens_without_changing_saved_text(reviewed):
    client, _, path, *_ = reviewed
    before = client.get(path, headers=OWNER).json()
    result = client.post(path + "/term-statistics", headers=OWNER,
                         json={"profile": "content", "include_numbers": True, "stopwords": [" 질량 ", "질량"]}).json()
    assert result["options"]["stopwords"] == ["질량"]
    assert result["included_tokens"] == 2
    assert "VV" in result["included_pos"] and "SN" in result["included_pos"]
    assert all(t["term"] != "질량" for t in result["terms"])
    zero = client.post(path + "/term-statistics", headers=OWNER, json={"stopwords": ["질량", "속도", "에너지"]}).json()
    assert zero["terms"] == [] and len(zero["speakers"]) == 2
    assert all(s["included_tokens"] == 0 and s["terms"] == [] for s in zero["speakers"])
    assert client.get(path, headers=OWNER).json() == before


def test_shared_read_only_and_authoritative_access(reviewed):
    client, _, path, _, job, _ = reviewed
    endpoint = path + "/term-statistics"
    assert client.post(endpoint, json={}).status_code == 401
    for headers in [OTHER, ADMIN]:
        assert client.post(endpoint, headers=headers, json={}).status_code == 404
    other = client.get("/api/v1/me", headers=OTHER).json()
    pid = job["project_id"]
    project = client.get(f"/api/v1/projects/{pid}", headers=OWNER).json()
    shared = client.post(f"/api/v1/projects/{pid}/collaborators", headers=OWNER,
                         json={"email": other["email"], "revision": project["revision"]})
    assert shared.status_code == 200
    assert client.post(endpoint, headers=OTHER, json={}).json() == client.post(endpoint, headers=OWNER, json={}).json()
    assert client.request("DELETE", f"/api/v1/projects/{pid}/collaborators/{other['uid']}", headers=OWNER,
                          json={"revision": shared.json()["revision"]}).status_code == 200
    assert client.post(endpoint, headers=OTHER, json={}).status_code == 404


@pytest.mark.parametrize("options", [{"profile": "all"}, {"include_numbers": "true"}, {"stopwords": [" "]},
                                    {"stopwords": ["x" * 61]}, {"stopwords": ["x"] * 101}, {"text": "arbitrary"}])
def test_strict_options_reject_arbitrary_text_and_oversized_lists(reviewed, options):
    client, _, path, *_ = reviewed
    assert client.post(path + "/term-statistics", headers=OWNER, json=options).status_code == 422


def test_busy_slot_released_and_model_failure_never_returns_fake_result(reviewed, monkeypatch):
    client, _, path, *_ = reviewed
    endpoint = path + "/term-statistics"
    assert terms._slot.acquire(blocking=False)
    try:
        assert client.post(endpoint, headers=OWNER, json={}).status_code == 429
    finally:
        terms._slot.release()
    real = terms.tokenizer
    monkeypatch.setattr(terms, "tokenizer", lambda: (_ for _ in ()).throw(OSError("model missing")))
    assert client.post(endpoint, headers=OWNER, json={}).status_code == 503
    monkeypatch.setattr(terms, "tokenizer", real)
    assert client.post(endpoint, headers=OWNER, json={}).status_code == 200


@pytest.mark.parametrize("limit,value", [("MAX_CHARACTERS", 1), ("MAX_SEGMENTS", 1), ("MAX_SPEAKERS", 1)])
def test_input_bounds_reject_before_model_work(reviewed, monkeypatch, limit, value):
    client, _, path, *_ = reviewed
    monkeypatch.setattr(terms, limit, value)
    monkeypatch.setattr(terms, "tokenizer", lambda: pytest.fail("must reject before model"))
    assert client.post(path + "/term-statistics", headers=OWNER, json={}).status_code == 422


@pytest.mark.parametrize("limit", ["MAX_TOKENS", "MAX_UNIQUE"])
def test_output_bounds_fail_instead_of_silent_partial_report(reviewed, monkeypatch, limit):
    client, _, path, *_ = reviewed
    monkeypatch.setattr(terms, limit, 1)
    response = client.post(path + "/term-statistics", headers=OWNER, json={})
    assert response.status_code == 422 and "terms" not in response.json()
    assert terms._slot.acquire(blocking=False)
    terms._slot.release()


def test_manual_reviewed_included_then_deleted_excluded(reviewed):
    client, _, path, *_ = reviewed
    current = client.get(path, headers=OWNER).json()
    inserted = client.post(path + "/insert", headers=OWNER, json={
        "request_id": str(uuid4()), "structure_revision": current["structure_revision"],
        "segment_revisions": {s["id"]: s["revision"] for s in current["segments"]},
        "text": "수동용어", "speaker": "수동 화자", "start_ms": 1500, "end_ms": 1700})
    assert inserted.status_code == 200, inserted.text
    manual = next(s for s in inserted.json()["transcript"]["segments"] if s.get("manually_added"))
    saved, _ = edit(client, path, manual, text="수동용어", speaker="수동 화자")
    assert saved.status_code == 200
    with_manual = client.post(path + "/term-statistics", headers=OWNER, json={}).json()
    assert manual["id"] in with_manual["reviewed_segment_ids"]
    current = client.get(path, headers=OWNER).json()
    deletion = client.post(path + "/delete", headers=OWNER, json={"request_id": str(uuid4()),
        "structure_revision": current["structure_revision"], "segment_id": manual["id"], "revision": saved.json()["revision"]})
    assert deletion.status_code == 200
    without = client.post(path + "/term-statistics", headers=OWNER, json={}).json()
    assert manual["id"] not in without["segment_revisions"] and without["counts"]["analyzed"] == 2


def test_deterministic_pos_case_stopword_and_denominator_rules():
    tokens = [("질량", "NNG"), ("질량", "NNP"), ("kg", "SL"), ("Kg", "SL"),
              ("3.0", "SN"), ("아니", "MAG"), ("변하", "VV-R"), ("은", "JX")]
    engine = SimpleNamespace(tokenize=lambda text, **kw: [SimpleNamespace(form=form, tag=tag, start=0, len=1) for form, tag in tokens])
    segments = [{"id": "a", "speaker": "A", "text": "untouched"}]
    default = terms.summarize(segments, terms.TermOptions(), engine)
    assert default["included_tokens"] == 4 and default["unique_terms"] == 4
    assert {t["pos"] for t in default["terms"] if t["term"] == "질량"} == {"NNG", "NNP"}
    filtered = terms.summarize(segments, terms.TermOptions(profile="content", include_numbers=True, stopwords=["kg"]), engine)
    assert filtered["included_tokens"] == 6
    assert {t["term"] for t in filtered["terms"]} == {"질량", "Kg", "3.0", "아니", "변하"}
    assert filtered["emitted_tokens"] == 8 and segments[0]["text"] == "untouched"


def test_actual_numbers_units_negation_and_unicode_are_analysis_only():
    original = "  아니야. 질량은 3.0 kg이고 속도는 5 m/s, 변하지 않아. 질량은 속도가 아니다.  "
    segments = [{"id": "a", "text": original, "speaker": "검증"}]
    result = terms.summarize(segments, terms.TermOptions(profile="content", include_numbers=True), terms.tokenizer())
    forms = {t["term"] for t in result["terms"]}
    assert {"질량", "kg", "속도", "3.0", "5", "않"} <= forms
    assert any(t["pos"] == "VCN" for t in result["terms"])
    assert segments == [{"id": "a", "text": original, "speaker": "검증"}]


def test_archived_read_is_allowed_but_tampered_source_is_rejected(reviewed):
    client, app, path, _, job, run = reviewed
    project_path = f"/api/v1/projects/{job['project_id']}"
    project = client.get(project_path, headers=OWNER).json()
    assert client.request("DELETE", project_path, headers=OWNER, json={"revision": project["revision"]}).status_code == 200
    assert client.post(path + "/term-statistics", headers=OWNER, json={}).status_code == 200
    raw = app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json"
    raw.write_text("{}", encoding="utf-8")
    assert client.post(path + "/term-statistics", headers=OWNER, json={}).status_code == 409
