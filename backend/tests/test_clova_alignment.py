from types import SimpleNamespace

from app.services.clova_alignment import (
    align_clova_sentences,
    build_clova_alignment,
    build_common_time_axis,
    split_clova_row,
)


def segment(identifier, start, end, text):
    return SimpleNamespace(id=identifier, start_ms=start, end_ms=end, text=text)


def transcript(provider, segments):
    return SimpleNamespace(provider=provider, segments=segments)


def test_split_preserves_offsets_and_does_not_assign_end_times():
    row = {"row": 42, "speaker_id": "clova:a", "speaker": "학생 1", "start_ms": 1200,
           "text": "질량이 증가하면 빨라진다고 생각해. 그런데 단위는 kg이야."}
    parts = split_clova_row(row)
    assert len(parts) == 2
    spans = [row["text"][p["source_char_start"]:p["source_char_end"]] for p in parts]
    assert " ".join(spans) == row["text"]
    assert all(part["source_start_ms"] == 1200 and part["end_ms"] is None for part in parts)
    assert [part["sentence_order"] for part in parts] == [1, 2]


def test_repetition_is_kept_as_one_conservative_source_row():
    parts = split_clova_row({"row": 1, "text": "응 응", "start_ms": 0, "speaker": "학생"})
    assert len(parts) == 1
    assert parts[0]["split_confidence"] == "LOW"


def test_common_axis_uses_only_observed_cloudflare_google_times():
    axis = build_common_time_axis({
        "cloudflare": transcript("cloudflare", [segment("cf1", 0, 1000, "질량")]),
        "google": transcript("google", [segment("g1", 100, 900, "질량")]),
        "clova": transcript("clova", [segment("c1", 0, None, "질량")]),
    })
    assert len(axis) == 1
    assert axis[0]["start_ms"] == 0 and axis[0]["end_ms"] == 1000
    assert set(axis[0]["provider_segments"]) == {"cloudflare", "google"}


def test_alignment_supports_many_clova_sentences_to_one_axis_and_unaligned():
    axis = [{"id": "axis-1", "start_ms": 0, "end_ms": 2000,
             "provider_segments": {"cloudflare": ["cf1"], "google": ["g1"]},
             "texts": {"cloudflare": "질량 증가", "google": "질량 증가"}}]
    sentences = [
        {"id": "c1", "source_start_ms": 0, "text": "질량", "source_row_id": "1"},
        {"id": "c2", "source_start_ms": 500, "text": "증가", "source_row_id": "1"},
        {"id": "c3", "source_start_ms": None, "text": "시간 미상", "source_row_id": "2"},
    ]
    result = align_clova_sentences(axis, sentences)
    assert result[0]["status"] == "AVAILABLE"
    assert result[1]["relation"] == "N_TO_1"
    assert result[2]["status"] == "UNALIGNED"


def test_build_alignment_marks_sentence_layer_limits():
    result = build_clova_alignment({"cloudflare": transcript("cloudflare", []), "google": transcript("google", [])},
                                   [{"row": 1, "start_ms": 0, "speaker": "교사", "speaker_id": "clova:t", "text": "안녕하세요."}])
    assert result["algorithm"] == "clova-sentence-axis-v1"
    assert result["matches"][0]["status"] == "UNALIGNED"
    assert "SPLIT_IS_NOT_TIMING_CONFIRMATION" in result["limitations"]
