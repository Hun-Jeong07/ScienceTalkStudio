from app.providers.contracts import ProviderTranscript
from app.schemas.models import CanonicalSegment
from app.services.boundary_reconstruction import reconstruct_boundaries


def provider(name, segments):
    return ProviderTranscript(
        provider=name,
        model="fixture",
        mode="live",
        text=" ".join(segment.text for segment in segments),
        segments=segments,
    )


def segment(identifier, start, end, text, *, speaker_id=None, label=None, source="provider"):
    return CanonicalSegment(
        id=identifier,
        start_ms=start,
        end_ms=end,
        text=text,
        speaker_id=speaker_id,
        speaker_label=label,
        timestamp_source=source,
    )


def test_reconstructs_long_chunk_at_independent_boundaries_without_slicing_text():
    result = reconstruct_boundaries({
        "cloudflare": provider("cloudflare", [segment("cf", 0, 30_000, "긴 원문", source="chunk")]),
        "google": provider("google", [
            segment("g1", 0, 9_000, "첫 문장"),
            segment("g2", 9_000, 19_000, "둘째 문장"),
            segment("g3", 19_000, 30_000, "셋째 문장"),
        ]),
    })
    assert [(item["start_ms"], item["end_ms"]) for item in result["candidates"]] == [
        (0, 9_000), (9_000, 19_000), (19_000, 30_000)
    ]
    assert all(item["split_required"] for item in result["candidates"])
    assert all(item["text_status"] == "TEXT_SPLIT_REQUIRED" for item in result["candidates"])
    assert all(item["end_observed"] for item in result["candidates"])


def test_clova_start_only_ends_are_marked_as_inferred_and_speakers_stay_candidates():
    result = reconstruct_boundaries({
        "cloudflare": provider("cloudflare", [segment("cf", 0, 4_000, "전체 조각", source="chunk")]),
        "clova": provider("clova", [
            segment("c1", 0, None, "교사 발화", speaker_id="clova:teacher", label="교사"),
            segment("c2", 2_000, None, "학생 발화", speaker_id="clova:student", label="학생 1"),
        ]),
    })
    assert [(item["start_ms"], item["end_ms"]) for item in result["candidates"]] == [(0, 2_000), (2_000, 4_000)]
    assert result["candidates"][0]["end_observed"] is False
    assert result["candidates"][0]["end_source"] == "next_observed_start"
    assert result["candidates"][0]["speaker_status"] == "CANDIDATE"
    assert "CLOVA_END_TIMES_INFERRED" in result["limitations"]


def test_reports_one_to_many_and_multiple_speaker_uncertainty():
    result = reconstruct_boundaries({
        "cloudflare": provider("cloudflare", [segment("cf", 0, 10_000, "긴 문장", speaker_id="cf:1")]),
        "clova": provider("clova", [
            segment("c1", 0, 4_000, "가", speaker_id="clova:a", label="학생 1"),
            segment("c2", 4_000, 7_000, "나", speaker_id="clova:b", label="학생 2"),
            segment("c3", 7_000, 10_000, "다", speaker_id="clova:a", label="학생 1"),
        ]),
    })
    first = result["candidates"][0]
    assert first["relations"]["cloudflare"] == "1_TO_N"
    assert first["speaker_status"] == "UNCERTAIN"
    assert {item["speaker_id"] for item in first["speaker_candidates"]} == {"cf:1", "clova:a"}
    assert any({item["speaker_id"] for item in candidate["speaker_candidates"]} >= {"cf:1", "clova:b"}
               for candidate in result["candidates"])


def test_vad_is_evidence_only_and_unknown_times_do_not_create_boundaries():
    result = reconstruct_boundaries(
        {"cloudflare": provider("cloudflare", [segment("unknown", None, None, "모름", source="unknown")])},
        vad_intervals=[(100, 900)],
    )
    assert result["candidates"] == []
    assert "NO_PROVIDER_TIMESTAMPS" in result["limitations"]


def test_vad_boundaries_are_candidates_not_observed_provider_ends():
    result = reconstruct_boundaries(
        {"cloudflare": provider("cloudflare", [segment("chunk", 0, 3_000, "긴 조각", source="chunk")])},
        vad_intervals=[(900, 1_800)],
    )
    assert [(item["start_ms"], item["end_ms"]) for item in result["candidates"]] == [
        (0, 900), (900, 1_800), (1_800, 3_000)
    ]
    assert all(item["boundary_source"] == "vad_candidate" for item in result["candidates"])
    assert [item["end_observed"] for item in result["candidates"]] == [False, False, True]
    assert result["candidates"][-1]["end_source"] == "observed"
    assert "VAD_IS_A_BOUNDARY_CANDIDATE_NOT_SPEECH_TRUTH" in result["limitations"]


def test_zero_duration_observation_is_preserved_for_researcher_review():
    result = reconstruct_boundaries(
        {"google": provider("google", [segment("zero", 2_000, 2_000, "짧은 관측")])},
        duration_ms=4_000,
    )
    assert result["observations"][0]["kind"] == "zero_duration"
    assert result["candidates"]
    assert result["candidates"][0]["start_ms"] == 2_000
    assert result["candidates"][0]["end_ms"] == 4_000
    assert "ZERO_DURATION_REQUIRES_REVIEW" in result["limitations"]
