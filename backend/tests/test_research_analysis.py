from collections import Counter
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.services import research_analysis as research
from app.services.term_statistics import TermOptions, summarize, tokenizer
from app.services.tfidf import group_documents
from test_term_statistics import reviewed
from test_uploads import OWNER, setup


def corpus():
    return [({"id": "a", "speaker": "A"}, Counter({("질량", "NNG"): 2, ("속도", "NNG"): 1})),
            ({"id": "b", "speaker": "B"}, Counter({("질량", "NNG"): 1, ("에너지", "NNG"): 2})),
            ({"id": "c", "speaker": "A"}, Counter())]


def test_cooccurrence_counts_each_utterance_once_and_jaccard():
    data = corpus(); before = deepcopy(data)
    result = research.cooccurrence(data)
    assert result["document_count"] == 3 and result["selected_vocabulary"] == 3
    assert not result["vocabulary_limited"] and len(result["pairs"]) == 2
    for pair in result["pairs"]:
        assert pair["count"] == 1 and pair["jaccard"] == .5
        assert {pair["left_df"], pair["right_df"]} == {1, 2}
    assert data == before


def test_cooccurrence_has_no_self_pair_and_declares_top_vocabulary_limit(monkeypatch):
    monkeypatch.setattr(research, "COOCCURRENCE_VOCABULARY", 2)
    result = research.cooccurrence(corpus())
    assert result["vocabulary_limited"] and result["eligible_vocabulary"] == 3
    assert len(result["pairs"]) == 1
    assert result["pairs"][0]["left"] != result["pairs"][0]["right"]
    assert research.cooccurrence([])["pairs"] == []


def test_actual_kiwi_offsets_are_utf16_and_reference_exact_saved_surface():
    text = "😀 질량은 질량이다. 속도는 3.0 kg이 아니다."
    result = summarize([{"id": "a", "text": text, "speaker": "A"}], TermOptions(profile="content", include_numbers=True), tokenizer())
    encoded = text.encode("utf-16-le")
    spans = result["evidence"][0]["spans"]
    mass = [s for s in spans if s["term"] == "질량"]
    assert len(mass) == 2 and mass[0]["start"] == 3
    for s in mass:
        assert encoded[s["start"] * 2:s["end"] * 2].decode("utf-16-le") == "질량"
    assert len(spans) == result["included_tokens"]


def test_filtered_terms_are_absent_from_evidence_and_other_research_outputs():
    result = summarize([{"id": "a", "text": "질량 질량 속도", "speaker": "A"}], TermOptions(stopwords=["질량"]), tokenizer())
    assert all(s["term"] != "질량" for s in result["evidence"][0]["spans"])
    assert result["cooccurrence"]["pairs"] == []
    assert [s["term"] for s in result["similarity"]["documents"][0]["terms"]] == ["속도"]


def test_utterance_similarity_vectors_remain_available_in_speaker_mode():
    segments = [{"id": "a", "text": "질량 속도", "speaker": "A"}, {"id": "b", "text": "질량 에너지", "speaker": "A"}]
    result = summarize(segments, TermOptions(tfidf_unit="speaker"), tokenizer())
    assert result["tfidf"]["document_count"] == 1
    assert [d["id"] for d in result["similarity"]["documents"]] == ["a", "b"]
    assert result["topic_model"]["status"] == "disabled"


def test_lda_does_not_fit_when_disabled_or_insufficient():
    assert research.topic_model([], 0)["status"] == "disabled"
    assert research.topic_model([], 2)["status"] == "insufficient"
    assert research.topic_model(group_documents(corpus(), "utterance"), 3)["status"] == "insufficient"


@pytest.mark.parametrize("limit", ["TOPIC_MAX_DOCUMENTS", "TOPIC_MAX_VOCABULARY", "TOPIC_MAX_TOKENS"])
def test_lda_limits_are_explicit_without_partial_training(monkeypatch, limit):
    monkeypatch.setattr(research, limit, 1)
    result = research.topic_model(group_documents(corpus(), "utterance"), 2)
    assert result["status"] == "limited" and result["topics"] == result["documents"] == []


def test_real_lda_is_reproducible_normalized_and_excludes_zero_documents():
    documents = group_documents(corpus(), "utterance")
    before = deepcopy(documents)
    result = research.topic_model(documents, 2)
    assert result["status"] == "ready" and result["library_version"] == "1.9.1"
    assert result["excluded_empty_document_ids"] == ["c"]
    assert result["method"]["input"] == "raw_kiwi_counts"
    assert len(result["topics"]) == len(result["documents"]) == 2
    assert sum(t["share"] for t in result["topics"]) == pytest.approx(1, abs=1e-7)
    assert all(sum(d["weights"]) == pytest.approx(1, abs=1e-7) for d in result["documents"])
    assert all(sum(t["weight"] for t in topic["terms"]) == pytest.approx(1, abs=1e-7) for topic in result["topics"])
    assert result == research.topic_model(documents, 2) and documents == before


def test_api_all_research_views_use_same_reviewed_snapshot_and_never_write(reviewed):
    client, app, path, _, _, run = reviewed
    before = client.get(path, headers=OWNER).json()
    snapshot = app.state.review.repo.snapshot(run)
    history = client.get(path + "/history", headers=OWNER).json()
    response = client.post(path + "/term-statistics", headers=OWNER, json={"topic_count": 2})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["topic_model"]["status"] == "ready"
    assert [e["segment_id"] for e in result["evidence"]] == result["reviewed_segment_ids"]
    assert len(result["similarity"]["documents"]) == result["cooccurrence"]["document_count"] == 2
    assert client.get(path, headers=OWNER).json() == before
    assert client.get(path + "/history", headers=OWNER).json() == history
    assert app.state.review.repo.snapshot(run) == snapshot


@pytest.mark.parametrize("value", [1, 7, -1, "2", True])
def test_invalid_topic_count_is_rejected(reviewed, value):
    client, _, path, *_ = reviewed
    assert client.post(path + "/term-statistics", headers=OWNER, json={"topic_count": value}).status_code == 422


def test_invalid_source_offsets_fail_without_a_fake_context():
    engine = SimpleNamespace(tokenize=lambda *a, **kw: [SimpleNamespace(form="질량", tag="NNG", start=3, len=3)])
    with pytest.raises(ValueError):
        summarize([{"id": "a", "text": "질량", "speaker": "A"}], TermOptions(), engine)


def test_actual_kiwi_zero_length_copula_counts_without_invented_source_text():
    result = summarize([{"id": "a", "text": "사과예요. 내 거야.", "speaker": "A"}], TermOptions(profile="content"), tokenizer())
    entry = result["evidence"][0]
    assert any(t["term"] == "이" and t["pos"] == "VCP" for t in entry["unlocated"])
    assert all(s["end"] > s["start"] for s in entry["spans"])
    assert result["included_tokens"] == len(entry["spans"]) + sum(t["count"] for t in entry["unlocated"])
