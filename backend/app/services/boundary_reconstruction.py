"""Evidence-only reconstruction of utterance boundary candidates.

ASR providers do not expose the same time resolution.  This module creates a
separate candidate layer from observed provider/VAD boundaries; it never
rewrites a provider transcript or the researcher's saved review.  Ends made
from a following start or the recording duration are explicitly marked as
estimated.
"""
from __future__ import annotations

from collections import defaultdict

MAX_CANDIDATES = 5000
COARSE_MS = 15_000
DEDUPE_MS = 40


def _valid_start(segment):
    return type(segment.start_ms) is int and segment.start_ms >= 0 and segment.timestamp_source != "unknown"


def _valid_end(segment):
    return (
        _valid_start(segment)
        and type(segment.end_ms) is int
        and segment.end_ms > segment.start_ms
    )


def _precise(segment):
    return _valid_end(segment) and segment.timestamp_source not in {"chunk", "unknown"}


def _anchor_sources(anchors, value):
    return [item for item in anchors if abs(item["ms"] - value) <= DEDUPE_MS]


def _confidence(start_sources, end_sources, estimated_end):
    if not end_sources or estimated_end:
        return "LOW"
    providers = {item["provider"] for item in start_sources + end_sources}
    if len(providers) >= 2:
        return "HIGH"
    return "MEDIUM"


def reconstruct_boundaries(transcripts, *, duration_ms=None, vad_intervals=()):
    """Return immutable, review-only utterance boundary candidates.

    A provider segment can be coarse (for example a 30-second chunk),
    start-only (the confirmed CLOVA Note shape), or precise.  A coarse span is
    split only at an independently observed provider/VAD boundary.  Text is
    deliberately not sliced because no word-level timing is present in the
    current provider contract; the UI therefore asks the researcher to split
    the saved text manually.
    """
    entries = []
    for provider, transcript in transcripts.items():
        for segment in transcript.segments:
            if not _valid_start(segment):
                continue
            entries.append((provider, segment))

    if not entries:
        return {
            "algorithm": "observed-boundaries-v1",
            "candidates": [],
            "observations": [],
            "limitations": ["NO_PROVIDER_TIMESTAMPS"],
        }

    observations = []
    starts = []
    ends = []
    for provider, segment in entries:
        if _valid_start(segment) and segment.end_ms == segment.start_ms:
            # Keep provider-reported zero-length observations visible. They are
            # not playable intervals and must be reviewed rather than silently
            # turning into a fabricated utterance.
            kind = "zero_duration"
        else:
            kind = "precise" if _precise(segment) else "start_only"
        observations.append({
            "provider": provider,
            "segment_id": segment.id,
            "speaker_id": segment.speaker_id,
            "speaker_label": segment.speaker_label,
            "start_ms": segment.start_ms,
            "end_ms": segment.end_ms if _valid_end(segment) else None,
            "timestamp_source": segment.timestamp_source,
            "kind": kind,
        })
        starts.append({"ms": segment.start_ms, "provider": provider, "segment_id": segment.id, "kind": kind})
        if _valid_end(segment):
            ends.append({"ms": segment.end_ms, "provider": provider, "segment_id": segment.id, "kind": kind})

    vad = []
    for interval in vad_intervals or ():
        if not isinstance(interval, (list, tuple)) or len(interval) != 2:
            continue
        start, end = interval
        if type(start) is int and type(end) is int and 0 <= start < end:
            vad.append((start, end))

    coarse = []
    for provider, segment in entries:
        if _valid_end(segment) and (segment.end_ms - segment.start_ms >= COARSE_MS or segment.timestamp_source == "chunk"):
            coarse.append((provider, segment))

    # If all providers are already fine-grained, expose their observed spans
    # as candidates rather than manufacturing smaller boundaries.
    spans = coarse or [(provider, segment) for provider, segment in entries if _valid_end(segment)]
    if not spans:
        spans = [(provider, segment) for provider, segment in entries]

    candidates = []
    for provider, base in spans:
        base_start = base.start_ms
        base_end = base.end_ms if _valid_end(base) else None
        internal = []
        for item in starts:
            if item["provider"] == provider and item["segment_id"] == base.id:
                continue
            if item["ms"] > base_start and (base_end is None or item["ms"] < base_end):
                internal.append(item)
        for start, end in vad:
            if start > base_start and (base_end is None or start < base_end):
                internal.append({"ms": start, "provider": "vad", "segment_id": None, "kind": "vad"})
            if end > base_start and (base_end is None or end < base_end):
                internal.append({"ms": end, "provider": "vad", "segment_id": None, "kind": "vad_end"})
        points = [base_start] + sorted({item["ms"] for item in internal})
        if base_end is not None:
            points.append(base_end)
        elif duration_ms is not None and type(duration_ms) is int and duration_ms > base_start:
            points.append(duration_ms)
        for index, start in enumerate(points[:-1]):
            end = points[index + 1]
            if end <= start:
                continue
            start_sources = _anchor_sources(starts, start)
            end_sources = _anchor_sources(ends, end)
            estimated_end = not bool(end_sources)
            if estimated_end and end == base_end and base.timestamp_source == "chunk":
                end_source = "coarse_segment_end"
            elif estimated_end and end == duration_ms:
                end_source = "recording_duration"
            elif estimated_end:
                end_source = "next_observed_start"
            else:
                end_source = "observed"
            if any(item["provider"] == "vad" for item in internal if item["ms"] in {start, end}):
                boundary_source = "vad_candidate"
            elif any(item["kind"] == "start_only" for item in start_sources + end_sources):
                boundary_source = "clova_start_only"
            else:
                boundary_source = "provider_timestamps"

            mappings = defaultdict(list)
            speakers = defaultdict(list)
            for candidate_provider, segment in entries:
                if not _valid_end(segment):
                    if start <= segment.start_ms < end:
                        mappings[candidate_provider].append(segment.id)
                elif segment.start_ms < end and segment.end_ms > start:
                    mappings[candidate_provider].append(segment.id)
                if segment.speaker_id and ((not _valid_end(segment) and start <= segment.start_ms < end)
                                           or (_valid_end(segment) and segment.start_ms < end and segment.end_ms > start)):
                    speakers[segment.speaker_id].append({
                        "provider": candidate_provider,
                        "label": segment.speaker_label,
                        "segment_id": segment.id,
                    })
            relations = {}
            for candidate_provider, ids in mappings.items():
                if len(ids) > 1:
                    relations[candidate_provider] = "N_TO_1"
                elif any(
                    item["provider"] == candidate_provider
                    and item["start_ms"] < start
                    and item["end_ms"] is not None
                    and item["end_ms"] > end
                    for item in observations
                ):
                    relations[candidate_provider] = "1_TO_N"
                else:
                    relations[candidate_provider] = "1_TO_1"
            exact = any(
                item["provider"] == provider
                and item["segment_id"] == base.id
                and item["start_ms"] == start
                and item["end_ms"] == end
                for item in observations
            )
            candidate = {
                "id": f"boundary-{len(candidates) + 1}",
                "start_ms": start,
                "end_ms": end,
                "end_observed": not estimated_end,
                "end_source": end_source,
                "boundary_source": boundary_source,
                "boundary_confidence": _confidence(start_sources, end_sources, estimated_end),
                "split_required": not exact,
                "text_status": "EXACT_SOURCE_TEXT" if exact else "TEXT_SPLIT_REQUIRED",
                "source_segment_ids": sorted({segment_id for ids in mappings.values() for segment_id in ids}),
                "provider_mappings": dict(mappings),
                "relations": relations,
                "speaker_status": "UNCERTAIN" if len(speakers) > 1 else "CANDIDATE" if speakers else "UNASSIGNED",
                "speaker_candidates": [
                    {"speaker_id": speaker_id, "evidence": evidence}
                    for speaker_id, evidence in sorted(speakers.items())
                ],
            }
            candidates.append(candidate)
            if len(candidates) >= MAX_CANDIDATES:
                return {
                    "algorithm": "observed-boundaries-v1",
                    "candidates": candidates,
                    "observations": observations,
                    "truncated": True,
                    "limitations": ["CANDIDATE_LIMIT", "TEXT_SPLIT_REQUIRES_RESEARCHER_REVIEW"],
                }

    # Dedupe identical intervals created by multiple coarse providers while
    # preserving all source IDs and evidence.
    merged = {}
    for candidate in candidates:
        key = (candidate["start_ms"], candidate["end_ms"])
        current = merged.get(key)
        if current is None:
            merged[key] = candidate
            continue
        current["source_segment_ids"] = sorted(set(current["source_segment_ids"]) | set(candidate["source_segment_ids"]))
        for provider, ids in candidate["provider_mappings"].items():
            current["provider_mappings"][provider] = sorted(set(current["provider_mappings"].get(provider, [])) | set(ids))
        current["relations"].update(candidate["relations"])
        by_speaker = {item["speaker_id"]: item for item in current["speaker_candidates"]}
        for item in candidate["speaker_candidates"]:
            if item["speaker_id"] in by_speaker:
                evidence = by_speaker[item["speaker_id"]]["evidence"]
                evidence.extend(item["evidence"])
            else:
                current["speaker_candidates"].append(item)
        if len(current["speaker_candidates"]) > 1:
            current["speaker_status"] = "UNCERTAIN"
        elif current["speaker_candidates"] and current["speaker_status"] == "UNASSIGNED":
            current["speaker_status"] = "CANDIDATE"
        current["split_required"] = current["split_required"] or candidate["split_required"]
        current["text_status"] = "TEXT_SPLIT_REQUIRED" if current["split_required"] else current["text_status"]
        if candidate["boundary_confidence"] == "HIGH":
            current["boundary_confidence"] = "HIGH"
        elif current["boundary_confidence"] == "LOW" and candidate["boundary_confidence"] == "MEDIUM":
            current["boundary_confidence"] = "MEDIUM"
        current["end_observed"] = current["end_observed"] or candidate["end_observed"]
        if current["end_observed"]:
            current["end_source"] = "observed"

    result = list(merged.values())
    # A single coarse provider segment can span several reconstructed
    # candidates. Mark every affected candidate as 1:N, rather than hiding the
    # relation on only the first interval.
    provider_spans = defaultdict(list)
    for observation in observations:
        if observation["end_ms"] is None:
            continue
        provider_spans[(observation["provider"], observation["segment_id"])].append(observation)
    for candidate in result:
        for key, observations_for_segment in provider_spans.items():
            observation = observations_for_segment[0]
            if observation["start_ms"] < candidate["end_ms"] and observation["end_ms"] > candidate["start_ms"]:
                touched = sum(
                    1 for other in result
                    if observation["start_ms"] < other["end_ms"] and observation["end_ms"] > other["start_ms"]
                )
                if touched > 1:
                    candidate["relations"][key[0]] = "1_TO_N"
    for index, candidate in enumerate(sorted(result, key=lambda item: (item["start_ms"], item["end_ms"], item["id"])), 1):
        candidate["id"] = f"boundary-{index}"
    limitations = ["TEXT_SPLIT_REQUIRES_RESEARCHER_REVIEW"]
    if any(item["kind"] == "start_only" for item in observations):
        limitations.append("CLOVA_END_TIMES_INFERRED")
    if any(item["kind"] == "zero_duration" for item in observations):
        limitations.append("ZERO_DURATION_REQUIRES_REVIEW")
    if vad:
        limitations.append("VAD_IS_A_BOUNDARY_CANDIDATE_NOT_SPEECH_TRUTH")
    return {
        "algorithm": "observed-boundaries-v1",
        "candidates": sorted(result, key=lambda item: (item["start_ms"], item["end_ms"], item["id"])),
        "observations": observations,
        "truncated": False,
        "limitations": limitations,
    }
