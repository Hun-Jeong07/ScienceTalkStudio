from collections import Counter
from copy import deepcopy
from math import log, sqrt

import pytest

from app.services.tfidf import analyze
from test_review import edit
from test_term_statistics import reviewed
from test_uploads import OTHER, OWNER, setup


def corpus(rows, speakers=None):
    return [({"id": f"s{i}", "speaker": speakers[i] if speakers else f"speaker{i}"},
             Counter({(term, "NNG"): count for term, count in row.items()}))
            for i, row in enumerate(rows)]


def test_hand_calculated_smoothed_idf_l2_and_mean():
    data = corpus([{"공통": 2, "희귀": 1}, {"공통": 1}])
    before = deepcopy(data)
    result = analyze(data, "utterance")
    rare_idf = log(3 / 2) + 1
    length = sqrt(4 + rare_idf ** 2)
    global_rows = {r["term"]: r for r in result["terms"]}
    rare = global_rows["희귀"]
    common = global_rows["공통"]
    assert rare["idf"] == pytest.approx(rare_idf, abs=1e-8) and rare["document_frequency"] == 1
    assert rare["score"] == pytest.approx(rare_idf / length / 2, abs=1e-8)
    assert common["score"] == pytest.approx((2 / length + 1) / 2, abs=1e-8)
    assert common["idf"] == 1 and common["document_frequency"] == 2 and common["count"] == 3
    for document in result["documents"]:
        assert sum(t["score"] ** 2 for t in document["terms"]) == pytest.approx(1, abs=2e-8)
    assert data == before


def test_reference_matrix_matches_published_sklearn_default_example():
    # Official TfidfTransformer(norm='l2', smooth_idf=True, sublinear_tf=False) example.
    rows = [{"a": 3, "c": 1}, {"a": 2}, {"a": 3}, {"a": 4}, {"a": 3, "b": 2}, {"a": 3, "c": 2}]
    expected = [[.85151335, 0, .52433293], [1, 0, 0], [1, 0, 0], [1, 0, 0], [.55422893, .83236428, 0], [.63035731, 0, .77630514]]
    result = analyze(corpus(rows), "utterance")
    for document, vector in zip(result["documents"], expected):
        scores = {r["term"]: r["score"] for r in document["terms"]}
        assert [scores.get(term, 0) for term in "abc"] == pytest.approx(vector, abs=1e-8)


def test_rare_terms_receive_higher_weight_in_same_document():
    result = analyze(corpus([{"공통": 1, "희귀": 1}, {"공통": 1}, {"공통": 1}]), "utterance")
    rare, common = result["documents"][0]["terms"]
    assert rare["term"] == "희귀" and rare["score"] > common["score"]
    assert common["idf"] == 1


def test_empty_filtered_documents_stay_in_n_and_mean_denominator():
    result = analyze(corpus([{"질량": 1}, {}]), "utterance")
    assert result["document_count"] == 2 and result["nonempty_document_count"] == 1
    assert result["terms"][0]["score"] == .5
    assert result["terms"][0]["idf"] == pytest.approx(log(3 / 2) + 1, abs=1e-8)
    assert result["documents"][1]["terms"] == [] and result["documents"][1]["included_tokens"] == 0


@pytest.mark.parametrize("unit", ["utterance", "speaker"])
def test_empty_and_all_filtered_corpora_have_no_nan_or_fake_keywords(unit):
    import json
    empty = analyze([], unit)
    assert empty["document_count"] == 0 and empty["terms"] == empty["documents"] == []
    filtered = analyze(corpus([{}, {}], ["same", "same"]), unit)
    assert filtered["nonempty_document_count"] == 0 and filtered["terms"] == []
    assert filtered["vocabulary_size"] == 0
    json.dumps(filtered, allow_nan=False)


def test_speaker_unit_merges_counts_before_df_and_normalization():
    data = corpus([{"질량": 1}, {"질량": 1, "속도": 1}, {"속도": 1}], ["A", "A", "B"])
    by_segment, by_speaker = analyze(data, "utterance"), analyze(data, "speaker")
    assert by_segment["document_count"] == 3 and by_speaker["document_count"] == 2
    assert by_speaker["documents"][0]["segment_ids"] == ["s0", "s1"]
    mass = next(r for r in by_speaker["terms"] if r["term"] == "질량")
    assert mass["document_frequency"] == 1 and mass["count"] == 2
    assert next(r for r in by_segment["terms"] if r["term"] == "질량")["document_frequency"] == 2
    assert by_speaker == analyze(data, "speaker")


def test_one_speaker_is_single_document_and_rank_follows_tf():
    result = analyze(corpus([{"질량": 2}, {"속도": 1}], ["화자 미지정", "화자 미지정"]), "speaker")
    assert result["document_count"] == 1
    assert all(t["idf"] == 1 for t in result["terms"])
    assert result["terms"][0]["term"] == "질량" and result["terms"][0]["score"] == pytest.approx(2 / sqrt(5), abs=1e-8)


def test_pos_and_case_distinctions_and_tie_order_are_preserved():
    data = [({"id": "s", "speaker": "A"}, Counter({("kg", "SL"): 1, ("Kg", "SL"): 1, ("질량", "NNG"): 1, ("질량", "NNP"): 1}))]
    result = analyze(data, "utterance")
    assert [(t["term"], t["pos"]) for t in result["terms"]] == [("Kg", "SL"), ("kg", "SL"), ("질량", "NNG"), ("질량", "NNP")]
    assert all(t["score"] == .5 for t in result["terms"])


def test_actual_kiwi_endpoint_returns_reviewed_only_tfidf_without_writes(reviewed):
    client, app, path, _, _, run = reviewed
    before = client.get(path, headers=OWNER).json()
    history = client.get(path + "/history", headers=OWNER).json()
    records = app.state.review.repo.snapshot(run)
    result = client.post(path + "/term-statistics", headers=OWNER, json={}).json()
    tfidf = result["tfidf"]
    assert tfidf["document_unit"] == "utterance" and tfidf["document_count"] == 2
    assert [d["id"] for d in tfidf["documents"]] == result["reviewed_segment_ids"]
    assert {t["term"] for t in tfidf["terms"]} == {"질량", "에너지", "속도"}
    assert next(t for t in tfidf["terms"] if t["term"] == "질량")["document_frequency"] == 2
    assert client.get(path, headers=OWNER).json() == before
    assert client.get(path + "/history", headers=OWNER).json() == history
    assert app.state.review.repo.snapshot(run) == records


def test_selected_corpus_unit_and_stopwords_recompute_idf_from_same_saved_scope(reviewed):
    client, _, path, *_ = reviewed
    before = client.get(path, headers=OWNER).json()
    for s in before["segments"][:2]:
        assert edit(client, path, s, text=s["text"], speaker="같은 화자")[0].status_code == 200
    response = client.post(path + "/term-statistics", headers=OWNER, json={"tfidf_unit": "speaker", "stopwords": ["질량"]})
    assert response.status_code == 200
    result = response.json()
    assert result["options"]["tfidf_unit"] == "speaker"
    assert result["tfidf"]["document_count"] == 1
    assert {t["term"] for t in result["tfidf"]["terms"]} == {"속도", "에너지"}
    assert all(t["idf"] == 1 for t in result["tfidf"]["terms"])


@pytest.mark.parametrize("unit", ["project", "", 1, None])
def test_invalid_document_unit_rejected_without_review_write(reviewed, unit):
    client, _, path, *_ = reviewed
    before = client.get(path, headers=OWNER).json()
    assert client.post(path + "/term-statistics", headers=OWNER, json={"tfidf_unit": unit}).status_code == 422
    assert client.get(path, headers=OWNER).json() == before
