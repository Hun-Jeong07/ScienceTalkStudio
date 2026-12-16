"""Conservative CLOVA sentence splitting and provider alignment.

This module deliberately produces an evidence layer instead of rewriting the
immutable CLOVA transcript.  Sentence boundaries are inferred only from
observable punctuation/terminal endings; no timing is fabricated for a split
sentence.  The returned records are JSON-safe so they can be stored alongside
the original workbook and reviewed later.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
import unicodedata
from typing import Iterable, Mapping


_TERMINAL = re.compile(r"(?:[.!?。！？]+[\"'”’」』】)]*|(?:습니다|ㅂ니다|어요|아요|해요|예요|이에요|한다|한다|했다|한다|네요|군요|죠|까요|나요|인가요|다|요|네|죠)[\"'”’」』】)]*)$")
_UNIT = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:cm|mm|m|km|kg|g|mg|°C|K|Hz|Pa|N|J|W|%|도|초|분|초간))$", re.I)
_ABBREV = re.compile(r"(?:e\.g|i\.e|etc|vs|dr|mr|sr|prof)\.$", re.I)


@dataclass(frozen=True)
class ClovaSentence:
    id: str
    source_row_id: str
    speaker_id: str | None
    speaker_label: str | None
    text: str
    source_char_start: int
    source_char_end: int
    sentence_order: int
    split_rationale: str
    split_confidence: str
    source_start_ms: int | None
    end_ms: int | None = None

    def as_dict(self):
        return asdict(self)


def _safe_boundaries(text: str) -> list[int]:
    """Return conservative end offsets, retaining punctuation in each part."""
    boundaries: list[int] = []
    for match in re.finditer(r"[.!?。！？]+[\"'”’」』】)]*(?=\s+|$)", text):
        end = match.end()
        prefix = text[:end].rstrip()
        if _ABBREV.search(prefix) or _UNIT.search(prefix):
            continue
        boundaries.append(end)
    # Korean terminal endings are useful only when the next token is clearly
    # separated.  Avoid splitting numeric/unit expressions and very short
    # fragments, which are commonly discourse markers or stutters.
    for match in re.finditer(r"(?:습니다|ㅂ니다|어요|아요|해요|예요|이에요|한다|했다|네요|군요|죠|까요|나요|인가요|다|요|네)(?=\s+)", text):
        end = match.end()
        prefix = text[:end].rstrip()
        if _UNIT.search(prefix) or _ABBREV.search(prefix):
            continue
        if end < 2 or len(prefix.split()) < 2:
            continue
        boundaries.append(end)
    return sorted(set(boundaries))


def split_clova_row(row: Mapping, *, min_fragment_chars: int = 2) -> list[dict]:
    """Split one parsed CLOVA row without changing its source text or timing."""
    text = unicodedata.normalize("NFC", str(row.get("text", "")))
    row_id = str(row.get("row", row.get("id", "unknown")))
    starts = [0]
    for end in _safe_boundaries(text):
        if end < len(text):
            starts.append(end)
    parts: list[dict] = []
    for order, (start, next_start) in enumerate(zip(starts, starts[1:] + [len(text)]), 1):
        raw = text[start:next_start]
        left_trim = len(raw) - len(raw.lstrip())
        right_trimmed = raw.rstrip()
        start += left_trim
        end = start + len(right_trimmed.lstrip())
        fragment = text[start:end]
        if not fragment:
            continue
        # Repetition/stutter and unfinished short responses are preserved as a
        # single source row rather than being presented as confident splits.
        tokens = fragment.split()
        repeated = len(tokens) >= 2 and tokens[-1] == tokens[-2]
        if len(fragment) < min_fragment_chars or repeated:
            return [{
                "id": f"clova-row-{row_id}-s1", "source_row_id": row_id,
                "speaker_id": row.get("speaker_id"), "speaker_label": row.get("speaker"),
                "text": text, "source_char_start": 0, "source_char_end": len(text),
                "sentence_order": 1, "split_rationale": "UNSPLIT_AMBIGUOUS_OR_REPETITION",
                "split_confidence": "LOW", "source_start_ms": row.get("start_ms"), "end_ms": None,
            }]
        parts.append({
            "id": f"clova-row-{row_id}-s{order}", "source_row_id": row_id,
            "speaker_id": row.get("speaker_id"), "speaker_label": row.get("speaker"),
            "text": fragment, "source_char_start": start, "source_char_end": end,
            "sentence_order": order,
            "split_rationale": "SENTENCE_TERMINAL_PUNCTUATION_OR_ENDING" if len(starts) > 1 else "UNSPLIT",
            "split_confidence": "HIGH" if len(starts) > 1 else "MEDIUM",
            "source_start_ms": row.get("start_ms"), "end_ms": None,
        })
    if not parts:
        return [{
            "id": f"clova-row-{row_id}-s1", "source_row_id": row_id,
            "speaker_id": row.get("speaker_id"), "speaker_label": row.get("speaker"),
            "text": text, "source_char_start": 0, "source_char_end": len(text),
            "sentence_order": 1, "split_rationale": "UNSPLIT", "split_confidence": "MEDIUM",
            "source_start_ms": row.get("start_ms"), "end_ms": None,
        }]
    return parts


def split_clova_rows(rows: Iterable[Mapping]) -> list[dict]:
    result: list[dict] = []
    for row in rows:
        result.extend(split_clova_row(row))
    return result


def _tokens(text: str) -> set[str]:
    return {token.lower() for token in re.findall(r"[\w가-힣]+", text) if token}


def _similarity(left: str, right: str) -> float:
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


def build_common_time_axis(transcripts: Mapping[str, object]) -> list[dict]:
    """Create a common axis from observed Cloudflare/Google intervals only."""
    items = []
    for provider in ("cloudflare", "google"):
        transcript = transcripts.get(provider)
        for segment in getattr(transcript, "segments", []) if transcript else []:
            start, end = segment.start_ms, segment.end_ms
            if type(start) is int and type(end) is int and end > start:
                items.append((provider, segment))
    items.sort(key=lambda item: (item[1].start_ms, item[1].end_ms))
    axes: list[dict] = []
    for provider, segment in items:
        overlap = next((axis for axis in reversed(axes) if segment.start_ms < axis["end_ms"] and segment.end_ms > axis["start_ms"]), None)
        if overlap is None:
            axes.append({"id": f"axis-{len(axes)+1}", "start_ms": segment.start_ms, "end_ms": segment.end_ms,
                         "provider_segments": {provider: [segment.id]}, "texts": {provider: segment.text},
                         "boundary_evidence": [provider], "alignment_confidence": "MEDIUM"})
        else:
            overlap["start_ms"] = min(overlap["start_ms"], segment.start_ms)
            overlap["end_ms"] = max(overlap["end_ms"], segment.end_ms)
            overlap["provider_segments"].setdefault(provider, []).append(segment.id)
            overlap["texts"][provider] = (overlap["texts"].get(provider, "") + " " + segment.text).strip()
            overlap["boundary_evidence"] = sorted(set(overlap["boundary_evidence"] + [provider]))
            overlap["alignment_confidence"] = "HIGH" if len(overlap["boundary_evidence"]) == 2 else overlap["alignment_confidence"]
    return axes


def align_clova_sentences(common_axis: list[dict], sentences: Iterable[Mapping], *, tolerance_ms: int = 1500) -> list[dict]:
    """Match each split sentence at most once; do not fabricate sentence times."""
    used: set[str] = set()
    result = []
    for sentence in sentences:
        start = sentence.get("source_start_ms")
        if type(start) is not int:
            result.append({"sentence_id": sentence["id"], "status": "UNALIGNED", "axis_ids": [], "evidence": ["CLOVA_START_MISSING"]})
            continue
        candidates = []
        for axis in common_axis:
            distance = 0 if axis["start_ms"] <= start <= axis["end_ms"] else min(abs(start-axis["start_ms"]), abs(start-axis["end_ms"]))
            if distance <= tolerance_ms:
                text_score = max((_similarity(sentence["text"], text) for text in axis["texts"].values()), default=0.0)
                candidates.append((distance, -text_score, axis))
        if not candidates:
            result.append({"sentence_id": sentence["id"], "status": "UNALIGNED", "axis_ids": [], "evidence": ["NO_COMMON_TIME_AXIS"]})
            continue
        candidates.sort(key=lambda item: (item[0], item[1], item[2]["id"]))
        _, neg_score, axis = candidates[0]
        score = -neg_score
        ambiguous = len(candidates) > 1 and candidates[1][0] == candidates[0][0] and abs(candidates[1][1] - candidates[0][1]) < 0.05
        status = "ALIGNMENT_UNCERTAIN" if ambiguous or score < 0.12 else "AVAILABLE"
        evidence = ["TIME_OVERLAP" if candidates[0][0] == 0 else "TIME_NEARBY", f"TEXT_SIMILARITY:{score:.2f}"]
        relation = "1_TO_N" if any(item["sentence_id"] != sentence["id"] and axis["id"] in item.get("axis_ids", []) for item in result) else "1_TO_1"
        if axis["id"] in used:
            relation = "N_TO_1"
        used.add(axis["id"])
        result.append({"sentence_id": sentence["id"], "status": status, "axis_ids": [axis["id"]], "relation": relation, "evidence": evidence})
    return result


def build_clova_alignment(transcripts: Mapping[str, object], rows: Iterable[Mapping]) -> dict:
    sentences = split_clova_rows(rows)
    axis = build_common_time_axis(transcripts)
    matches = align_clova_sentences(axis, sentences)
    return {"algorithm": "clova-sentence-axis-v1", "sentences": sentences, "common_time_axis": axis, "matches": matches,
            "limitations": ["SPLIT_IS_NOT_TIMING_CONFIRMATION", "CLOVA_END_TIMES_UNKNOWN", "HUMAN_REVIEW_REQUIRED"]}
