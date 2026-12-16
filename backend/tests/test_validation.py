import copy
import random

import pytest
from fastapi import HTTPException

from app.providers.contracts import PROVIDERS, ProviderTranscript
from app.schemas.models import CanonicalSegment
from app.services.validation import AlignmentLimit, align, compare, evaluate, tokens, vote
from test_transcription import ready, run_all, submit
from test_uploads import ADMIN, OTHER, OWNER, setup


def transcript(provider, parts):
    return ProviderTranscript(provider=provider, model="synthetic", mode="mock", text=" ".join(p[2] for p in parts), segments=[
        CanonicalSegment(id=f"s{i}", start_ms=start, end_ms=end, text=text, timestamp_source="mock" if start is not None else "unknown")
        for i, (start, end, text) in enumerate(parts)])


def report(parts, **changes):
    sources = {provider: transcript(provider, part) for provider, part in zip(PROVIDERS, parts)}
    for provider, update in changes.items():
        update(sources[provider])
    return compare(sources, {p: "SUCCEEDED" for p in sources})


def test_spacing_nfc_and_raw_originals_are_preserved():
    sources = {p: transcript(p, [(0, 1000, text)]) for p, text in zip(PROVIDERS, ["가 속도", "가속도", "가속도"])}
    before = copy.deepcopy(sources)
    output = compare(sources, {})
    row = output["segments"][0]
    assert row["status"] == "AGREED" and "SPACING_DIFFERENCE" in row["flags"]
    assert output["summary"]["auto_pass_units"] == 0  # still requires spacing review
    assert sources == before
    assert row["candidates"][0]["text"] == "가 속도"
    assert row["character_vote"]["text"] == "가속도"


def test_automatic_asr_consensus_is_separate_from_imported_clova():
    sources = {
        "cloudflare": transcript("cloudflare", [(0, 1000, "질량은 3 kg이다")]),
        "google": transcript("google", [(0, 1000, "질량은 3 kg이다")]),
        "clova": transcript("clova", [(0, None, "질량은 삼 kg이다")]),
    }
    result = compare(sources, {"cloudflare": "SUCCEEDED", "google": "SUCCEEDED", "clova": "SUCCEEDED"})
    row = result["segments"][0]
    assert row["automatic_asr_agreement"]["independent_asr"] is True
    assert row["automatic_asr_agreement"]["status"] == "FULL"
    assert row["agreement_detail"]["clova_role"] == "IMPORTED_RESEARCH_TRANSCRIPT"
    assert result["provider_roles"]["clova"] == "IMPORTED_RESEARCH_TRANSCRIPT"
    assert result["summary"]["automatic_asr_consensus"]["full_match_units"] == 1


def test_three_distinct_transcripts_with_common_word_are_partial_not_disagreement():
    result = compare({
        "cloudflare": transcript("cloudflare", [(0, 1000, "질량이 증가")]),
        "google": transcript("google", [(0, 1000, "질량이 감소")]),
        "clova": transcript("clova", [(0, 1000, "질량이 일정")]),
    }, {"cloudflare": "SUCCEEDED", "google": "SUCCEEDED", "clova": "SUCCEEDED"})
    row = result["segments"][0]
    assert row["status"] == "PARTIAL_AGREEMENT"
    assert row["agreement_detail"]["common_word_count"] == 1
    assert row["automatic_asr_agreement"]["status"] == "PARTIAL"


@pytest.mark.parametrize(("texts", "status"), [
    (["가", "가", "가"], "AGREED"), (["가", "가", "나"], "PARTIAL_AGREEMENT"),
    (["가", "나", "다"], "DISAGREEMENT"), (["가", "가"], "PARTIAL_AGREEMENT"),
    (["가"], "INSUFFICIENT_EVIDENCE"),
])
def test_evidence_never_upgrades_two_or_one_models(texts, status):
    result = report([[(0,1000,t)] for t in texts])
    assert result["segments"][0]["status"] == status
    assert bool(result["summary"]["auto_pass_units"]) == (status == "AGREED")


def test_many_to_one_alignment_does_not_duplicate_text_or_duration():
    result = report([[(0,1000,"질량은"),(1000,2000,"3kg")], [(0,2000,"질량은 3kg")], [(0,2000,"질량은 3kg")]])
    assert len(result["segments"]) == 1
    assert result["segments"][0]["status"] == "AGREED"
    assert result["summary"]["timed_duration_ms"] == 2000
    assert result["summary"]["duration_pass_rate"] == 1


def test_missing_is_only_reported_for_successful_providers_and_timed_gaps():
    for parts, status in [([[(0,1000,"가")],[],[]],"MISSING_IN_MULTIPLE"),
                          ([[(0,1000,"가")],[(0,1000,"가")],[]],"MISSING_IN_ONE")]:
        assert report(parts)["segments"][0]["status"] == status
    sources = {p:transcript(p,[(0,1000,"가")]) for p in ["cloudflare","openrouter"]}
    result = compare(sources,{"google":"FAILED"})
    assert result["segments"][0]["status"] == "PARTIAL_AGREEMENT"
    assert result["segments"][0]["missing_providers"] == []


def test_unknown_and_overlap_do_not_fabricate_alignment():
    result = report([[(0,1000,"가")],[(None,None,"가")],[(0,1000,"가")]])
    assert all(row["status"] == "UNALIGNED" for row in result["segments"])
    assert all(not row["missing_providers"] for row in result["segments"])
    result = report([[(0,1000,"가"),(500,1500,"나")],[(0,1500,"가 나")]])
    assert result["segments"][0]["status"] == "UNALIGNED"
    assert "OVERLAPPING_SEGMENTS" in result["segments"][0]["flags"]


def test_chunk_timestamps_are_not_automatic_pass():
    result = report([[(0,1000,"가")]]*3, cloudflare=lambda t: setattr(t.segments[0],"timestamp_source","chunk"))
    assert result["segments"][0]["status"] == "AGREED"
    assert result["summary"]["auto_pass_units"] == 0


def test_review_priority_separates_risk_reasons_and_keeps_researcher_unconfirmed():
    risky = report([[(0,30_000,"같은 긴 조각")]] * 3)["segments"][0]
    assert risky["priority"] == "high"
    assert risky["priority_score"] == 65
    assert set(risky["priority_reasons"]) >= {"LONG_SEGMENT", "FIXED_CHUNK_DURATION", "SPEAKER_UNCERTAIN"}
    assert risky["review_dimensions"] == {
        "transcript": "AGREED", "speaker": "UNCERTAIN", "boundary": "SPLIT_REQUIRED", "researcher": "UNCONFIRMED"
    }
    missing = report([[(None, None, "시간 없음")]] * 3)["segments"][0]
    assert missing["priority"] == "high" and "TIMING_MISSING" in missing["priority_reasons"]
    assert missing["review_dimensions"]["boundary"] == "MISSING"
    safe = report(
        [[(0, 1000, "정확한 발화")]] * 3,
        cloudflare=lambda t: setattr(t.segments[0], "speaker_id", "speaker-1"),
        google=lambda t: setattr(t.segments[0], "speaker_id", "speaker-1"),
        openrouter=lambda t: setattr(t.segments[0], "speaker_id", "speaker-1"),
    )
    assert safe["segments"][0]["priority"] == "low"
    assert safe["segments"][0]["review_dimensions"]["transcript"] == "AGREED"


def test_review_priority_puts_important_expression_difference_above_long_chunk():
    sources = {p: transcript(p, [(0, 1000, t)]) for p, t in zip(PROVIDERS, ["질량은 3kg 없다", "질량은 3kg 없다", "질량은 4g 있다"])}
    result = compare(sources, {}, ["질량"])
    important = result["segments"][0]
    long = report([[(2_000, 32_000, "긴 구간")]] * 3)["segments"][0]
    assert important["priority_score"] == 90
    assert "IMPORTANT_EXPRESSION_DIFFERENCE" in important["priority_reasons"]
    assert important["priority_score"] > long["priority_score"]
    assert important["review_dimensions"]["transcript"] == "DISPUTED"


def test_provider_alignment_status_does_not_call_uncertain_alignment_an_omission():
    sources = {p: transcript(p, [(0, 1000, "가")]) for p in ["cloudflare", "google"]}
    result = compare(sources, {"cloudflare": "SUCCEEDED", "google": "FAILED", "openrouter": "NOT_RUN", "clova": "SUCCEEDED"})
    statuses = result["segments"][0]["provider_statuses"]
    assert statuses["cloudflare"]["status"] == "AVAILABLE"
    assert statuses["google"]["status"] == "PROVIDER_FAILED"
    assert statuses["openrouter"]["status"] == "PROVIDER_NOT_RUN"
    assert statuses["clova"]["status"] == "POSSIBLE_OMISSION"


def test_negation_numbers_units_and_user_terms_are_review_candidates_only():
    sources = {p:transcript(p,[(0,1000,t)]) for p,t in zip(PROVIDERS,["질량은 3kg 없다", "질량은 3kg 없다", "무게는 4g 있다"])}
    row = compare(sources,{},["질량"])["segments"][0]
    assert set(row["flags"]) >= {"NEGATION_DIFFERENCE","NUMBER_DIFFERENCE","UNIT_DIFFERENCE","TERM_DIFFERENCE"}
    assert row["status"] == "PARTIAL_AGREEMENT" and not row["auto_pass"]
    assert row["candidates"][2]["text"] == "무게는 4g 있다"


def test_vote_insertions_deletions_and_ties_are_explicit():
    assert vote(["가 나", "가 나", "가 다"],"word",[10000])["text"] == "가 나"
    insertion = vote(["가", "가 나", "가 나"],"word",[10000])
    assert insertion["text"] == "가 나" and insertion["unresolved_count"] == 0
    assert vote(["가 나", "가", "가"],"word",[10000])["text"] == "가"
    tied = vote(["가", "나", "다"],"word",[10000])
    assert tied["text"] == "가" and tied["unresolved_count"] == 1
    assert tied["disputed"][0]["alternatives"][1] == {"token":"나","votes":1}


def test_alignment_limits_unknown_empty_denominators():
    with pytest.raises(AlignmentLimit):
        align(list("가"*1000),list("나"*1000),[4_000_000])
    row = report([[(0,1000,"가"*1000)],[(0,1000,"나"*1000)]])["segments"][0]
    assert row["status"] == "UNALIGNED" and "ALIGNMENT_LIMIT" in row["flags"]
    result = report([[],[],[]])
    assert result["summary"]["total_units"] == 0
    assert result["summary"]["auto_pass_rate"] is None
    assert result["summary"]["duration_pass_rate"] is None


def test_random_alignment_reconstructs_inputs_and_minimal_distance():
    rng = random.Random(12)
    for _ in range(100):
        a,b = ([rng.choice("가나다") for _ in range(rng.randrange(8))] for _ in range(2))
        pairs = align(a,b,[10000])
        assert [x for x,_ in pairs if x is not None] == a
        assert [y for _,y in pairs if y is not None] == b
        costs = list(range(len(b)+1))
        for i,x in enumerate(a,1):
            current = [i]
            for j,y in enumerate(b,1):
                current.append(min(costs[j]+1,current[-1]+1,costs[j-1]+(x!=y)))
            costs=current
        assert sum(x!=y for x,y in pairs) == costs[-1]


def test_cer_wer_accounting_and_zero_reference():
    result = evaluate("가 나 다", "가 라 다 마")
    assert result["wer"]["substitutions"] == 1 and result["wer"]["insertions"] == 1
    assert result["wer"]["errors"] == 2 and result["wer"]["reference_units"] == 3
    assert evaluate("가 나", "가나")["cer"]["rate"] == 0
    assert evaluate("가", "가나다")["cer"]["rate"] == 2
    assert evaluate("", "가")["cer"]["rate"] is None
    assert evaluate("가나", "")["cer"]["deletions"] == 2
    with pytest.raises(HTTPException):
        evaluate("가"*1000,"나"*1000)


def test_api_auth_provenance_read_only_and_limits(setup):
    client, app, path, _, job = ready(setup)
    run = submit(client,path)[0].json()
    url = f"{path}/{run['id']}/comparison"
    assert client.post(url,headers=OWNER,json={}).status_code == 409
    run_all(app)
    before = {str(p):p.read_bytes() for p in app.state.jobs.storage.root.rglob("*") if p.is_file()}
    response = client.post(url,headers=OWNER,json={"glossary":["質量"," 가속도 ","가속도"]})
    assert response.status_code == 200
    result = response.json()
    assert result["mode"] == "mock" and len(result["result_hashes"]) == 3
    assert result["glossary"] == ["質量","가속도"]
    assert result["summary"]["total_units"] == 6 and result["summary"]["auto_pass_units"] == 4
    after = {str(p):p.read_bytes() for p in app.state.jobs.storage.root.rglob("*") if p.is_file()}
    assert before == after
    assert client.post(url,json={}).status_code == 401
    for outsider in [OTHER,ADMIN]:
        assert client.post(url,headers=outsider,json={}).status_code == 404
    assert client.post(url,headers={"Authorization":"Bearer mock-pending"},json={}).status_code == 403
    for payload in [{"glossary":["a"]*101},{"glossary":["a"*61]},{"unknown":True}]:
        assert client.post(url,headers=OWNER,json=payload).status_code == 422
    assert client.post("/api/v1/evaluation",headers=OWNER,json={"reference":"가", "hypothesis":"나"}).json()["cer"]["rate"] == 1
    assert client.post("/api/v1/evaluation",json={"reference":"", "hypothesis":""}).status_code == 401
    assert client.post("/api/v1/evaluation",headers=OWNER,json={"reference":"a"*10001, "hypothesis":""}).status_code == 422
    from app.api.validation import analysis_slot
    with analysis_slot():
        assert client.post(url,headers=OWNER,json={}).status_code == 429
    assert client.post(url,headers=OWNER,json={}).status_code == 200
    file = app.state.transcription.folder(job["id"],run["id"])/"cloudflare.json"
    file.write_bytes(b"{}")
    assert client.post(url,headers=OWNER,json={}).status_code == 409
