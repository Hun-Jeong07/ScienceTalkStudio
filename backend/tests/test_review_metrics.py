from copy import deepcopy
import pytest
from app.services.review_metrics import review_metrics, timeline
from test_review import completed, edit
from test_uploads import OWNER, setup


def segment(a=0, b=1000, **changes):
    return {"start_ms": a, "end_ms": b, "text": "원문", "original_text": "원문", "status": "NEEDS_REVIEW", **changes}


def test_timeline_counts_three_way_overlap_only_once():
    assert timeline([(0, 500), (100, 400), (200, 300)]) == (500, 300)
    assert timeline([(0, 500), (500, 1000)]) == (1000, 0)
    assert timeline([]) == (0, 0)


def test_count_and_time_denominators_are_different_and_originals_unchanged():
    data = [segment(0, 1000, status="REVIEWED"), segment(500, 1500, status="REVIEWED", text="수정"),
            segment(1000, 2000, status="UNRESOLVED"), segment(None, None, manually_added=True)]
    before = deepcopy(data)
    m = review_metrics(data, 4)
    assert m["statuses"] == {"REVIEWED": 2, "NEEDS_REVIEW": 1, "UNRESOLVED": 1}
    assert m["reviewed_fraction"] == .5 and m["time"]["reviewed_coverage_fraction"] == .375
    assert m["time"]["transcript_covered_ms"] == 2000 and m["time"]["overlap_ms"] == 1000
    assert m["time"]["unknown_or_invalid_time_count"] == 1
    assert m["text_changed_count"] == 1 and m["manually_added_count"] == 1
    assert data == before


def test_empty_text_and_invalid_times_are_excluded_from_time_union():
    data = [segment(text=" ", status="REVIEWED"), segment(-1, 100), segment(100, 3000),
            segment(True, 100), segment(100, 100), segment(100, 200, timestamp_source="chunk")]
    m = review_metrics(data, 2)
    assert m["empty_text_count"] == 1 and m["reviewed_fraction"] == pytest.approx(1 / 6)
    assert m["time"]["transcript_covered_ms"] == 100 and m["time"]["reviewed_covered_ms"] == 0
    assert m["time"]["unknown_or_invalid_time_count"] == 4 and m["time"]["coarse_timed_count"] == 1


@pytest.mark.parametrize("duration", [None, 0, -1, float("nan"), True])
def test_missing_duration_never_fabricates_time_rate(duration):
    m = review_metrics([segment(status="REVIEWED", agreement="AGREED")], duration)
    assert m["time"]["recording_ms"] is None and m["time"]["reviewed_coverage_fraction"] is None
    assert review_metrics([], duration)["reviewed_fraction"] is None


def test_ai_agreement_is_not_human_review():
    assert review_metrics([segment(agreement="AGREED")], 1)["statuses"]["REVIEWED"] == 0


def test_metrics_expose_priority_and_speaker_review_counts_without_text_logging():
    data = [
        segment(status="REVIEWED", priority="high", review_dimensions={"speaker": "CONFIRMED"}),
        segment(status="NEEDS_REVIEW", priority="low", review_dimensions={"speaker": "CANDIDATE"}),
    ]
    result = review_metrics(data, 2)
    assert result["priority_counts"] == {"high": 1, "normal": 0, "low": 1}
    assert result["reviewed_by_priority"] == {"high": 1, "normal": 0, "low": 0}
    assert result["speaker_confirmed_count"] == 1
    assert "원문" not in str(result)


def test_saved_api_and_json_export_share_metrics_without_new_writes(setup, monkeypatch):
    client, app, path, _, _, run = completed(setup, monkeypatch)
    transcript = client.get(path, headers=OWNER).json()
    assert transcript["review_metrics"]["reviewed_fraction"] == 0
    assert edit(client, path, transcript["segments"][0])[0].status_code == 200
    before = app.state.review.repo.snapshot(run)
    history = client.get(path + "/history", headers=OWNER).json()
    reviewed = client.get(path, headers=OWNER).json()["review_metrics"]
    assert reviewed["reviewed_fraction"] == 1 and reviewed["time"]["reviewed_coverage_fraction"] == .5
    assert client.get(path + "/export?format=json", headers=OWNER).json()["review_metrics"] == reviewed
    assert app.state.review.repo.snapshot(run) == before
    assert client.get(path + "/history", headers=OWNER).json() == history
