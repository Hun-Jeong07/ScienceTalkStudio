"""Bounded, deterministic comparison of immutable ASR outputs. No audio or API calls.

Progressive equal-weight ROVER-style voting; see docs/validation.md for limits.
Normalization is internal (NFC and whitespace), never applied to stored originals.
"""
from collections import Counter
from itertools import combinations
import re
import unicodedata

from fastapi import HTTPException

from app.providers.contracts import RESULT_PROVIDERS, ProviderTranscript
from app.services.boundary_reconstruction import reconstruct_boundaries


class AlignmentLimit(Exception):
    pass


def tokens(text, unit):
    text = unicodedata.normalize("NFC", text)
    return text.split() if unit == "word" else list("".join(text.split()))


def align(left, right, budget):
    """Levenshtein alignment; deterministic diagonal/deletion/insertion ties."""
    if left == right:
        return list(zip(left, right))
    n, m = len(left), len(right)
    cells = (n + 1) * (m + 1)
    if cells > 600_000 or cells > budget[0]:
        raise AlignmentLimit()
    budget[0] -= cells
    trace = bytearray(cells)
    previous = list(range(m + 1))
    for j in range(1, m + 1):
        trace[j] = 2
    for i in range(1, n + 1):
        current = [i] + [0] * m
        trace[i * (m + 1)] = 1
        for j in range(1, m + 1):
            costs = (previous[j - 1] + (left[i - 1] != right[j - 1]), previous[j] + 1, current[j - 1] + 1)
            op = min(range(3), key=costs.__getitem__)
            current[j] = costs[op]
            trace[i * (m + 1) + j] = op
        previous = current
    result, i, j = [], n, m
    while i or j:
        op = trace[i * (m + 1) + j]
        result.append((left[i - 1] if op != 2 else None, right[j - 1] if op != 1 else None))
        i -= op != 2
        j -= op != 1
    return result[::-1]


def vote(texts, unit, budget):
    sequences = [tokens(text, unit) for text in texts]
    columns = [[token] for token in sequences[0]]
    for count, sequence in enumerate(sequences[1:], 1):
        # Keep an existing non-epsilon token as an alignment anchor.
        anchors = [Counter(v for v in column if v is not None).most_common(1)[0][0] for column in columns]
        updated, index = [], 0
        for old, new in align(anchors, sequence, budget):
            if old is None:
                updated.append([None] * count + [new])
            else:
                updated.append(columns[index] + [new])
                index += 1
        columns = updated
    result, disputed = [], []
    for index, column in enumerate(columns):
        counts = Counter(column)
        winner, support = counts.most_common(1)[0]  # stable provider order on ties
        unresolved = support * 2 <= len(texts)
        if len(counts) > 1:
            disputed.append({"index": index, "selected": winner, "unresolved": unresolved,
                             "alternatives": [{"token": t, "votes": v} for t, v in counts.items()]})
        if winner is not None:
            result.append(winner)
    return {"text": (" " if unit == "word" else "").join(result), "disputed": disputed,
            "unresolved_count": sum(d["unresolved"] for d in disputed)}


def error_rate(reference, hypothesis, unit, budget):
    ref, hyp = tokens(reference, unit), tokens(hypothesis, unit)
    pairs = align(ref, hyp, budget)
    substitutions = sum(a is not None and b is not None and a != b for a, b in pairs)
    deletions = sum(b is None for _, b in pairs)
    insertions = sum(a is None for a, _ in pairs)
    errors = substitutions + deletions + insertions
    return {"substitutions": substitutions, "deletions": deletions, "insertions": insertions,
            "errors": errors, "reference_units": len(ref), "hypothesis_units": len(hyp),
            "rate": errors / len(ref) if ref else None}


def evaluate(reference, hypothesis):
    try:
        budget = [2_000_000]
        return {"normalization": "NFC; character: whitespace removed; word: whitespace split; case/punctuation preserved",
                "cer": error_rate(reference, hypothesis, "char", budget),
                "wer": error_rate(reference, hypothesis, "word", budget)}
    except AlignmentLimit:
        raise HTTPException(422, "평가할 전사문을 더 짧은 구간으로 나누세요.") from None


def known_time(segment):
    return (segment.start_ms is not None and segment.end_ms is not None
            and 0 <= segment.start_ms < segment.end_ms and segment.timestamp_source != "unknown")


def known_start(segment):
    return segment.start_ms is not None and segment.start_ms >= 0 and segment.timestamp_source != "unknown"


def risk_flags(texts, terms):
    texts = [unicodedata.normalize("NFC", text) for text in texts]
    if len(texts) < 2:
        return []
    flags = []
    patterns = {
        "NEGATION_DIFFERENCE": r"없[가-힣]*|아니[가-힣]*|않[가-힣]*|못[가-힣]*|안(?=\s)|있[가-힣]*",
        "NUMBER_DIFFERENCE": r"[+-]?\d+(?:[.,]\d+)*",
        "UNIT_DIFFERENCE": r"(?<![A-Za-z])(?:kg|mg|g|km|cm|mm|m|ml|mL|L|kPa|Pa|kN|N|kW|W|kJ|J|mA|A|mV|V|Hz|mol)(?![A-Za-z])|°C|℃|%|킬로그램|그램|미터|리터|초|분",
        "DIRECTION_DIFFERENCE": r"증가[가-힣]*|감소[가-힣]*|크[가-힣]*|작[가-힣]*",
    }
    for flag, pattern in patterns.items():
        if len({tuple(re.findall(pattern, t)) for t in texts}) > 1:
            flags.append(flag)
    if terms and len({tuple(term for term in terms if term in unicodedata.normalize("NFC", t)) for t in texts}) > 1:
        flags.append("TERM_DIFFERENCE")
    if len({"".join(t.split()) for t in texts}) == 1 and len(set(texts)) > 1:
        flags.append("SPACING_DIFFERENCE")
    return flags


def compare(transcripts, provider_states, terms=(), *, duration_ms=None, vad_intervals=()):
    ordered = [key for key in RESULT_PROVIDERS if key in transcripts]
    entries = [(key, s) for key in ordered for s in transcripts[key].segments if s.text.strip()]
    if len(entries) > 5000 or sum(len(s.text) for _, s in entries) > 150_000:
        raise HTTPException(422, "결과가 큽니다. 비교할 녹음을 더 짧게 나누세요.")
    timed = sorted(((p, s) for p, s in entries if known_time(s)), key=lambda x: (x[1].start_ms, x[1].end_ms, x[0], x[1].id))
    groups = []
    end = -1
    for entry in timed:
        if entry[1].start_ms >= end:
            groups.append([])
        groups[-1].append(entry)
        end = max(end, entry[1].end_ms)
    uncertain_groups = set()
    for entry in (entry for entry in entries if not known_time(entry[1]) and known_start(entry[1])):
        matches = []
        for i, group in enumerate(groups):
            starts = [s.start_ms for _, s in group if known_time(s)]
            ends = [s.end_ms for _, s in group if known_time(s)]
            if starts and min(starts) - 1500 <= entry[1].start_ms < max(ends) + 1500:
                matches.append(i)
        if len(matches) == 1:
            groups[matches[0]].append(entry)
        elif matches:
            chosen = min(matches, key=lambda i: abs(min(s.start_ms for _, s in groups[i] if known_time(s)) - entry[1].start_ms))
            groups[chosen].append(entry)
            uncertain_groups.add(chosen)
        else:
            groups.append([entry])
            uncertain_groups.add(len(groups) - 1)
    for entry in (entry for entry in entries if not known_start(entry[1])):
        groups.append([entry])
        uncertain_groups.add(len(groups) - 1)
    rows, budget = [], [4_000_000]
    timeless_providers = {p for p, s in entries if not known_start(s)}
    for index, group in enumerate(groups):
        ranged = [(p, s) for p, s in group if known_time(s)]
        valid_time = bool(ranged)
        has_start_only = any(known_start(s) and not known_time(s) for _, s in group)
        by_provider = {p: [s for key, s in group if key == p] for p in ordered}
        candidates = [{"provider": p, "text": " ".join(s.text for s in by_provider[p]),
                       "segments": [s.model_dump() for s in by_provider[p]]} for p in ordered]
        texts = [c["text"] for c in candidates if c["text"].strip()]
        represented = {c["provider"] for c in candidates if c["text"].strip()}
        missing = [p for p in ordered if p not in represented and p not in timeless_providers] if valid_time else []
        flags = risk_flags(texts, terms)
        uncertain = not valid_time or index in uncertain_groups or any(p not in represented for p in timeless_providers)
        if has_start_only:
            flags.append("START_ONLY_TIMESTAMPS")
        if any(s.timestamp_source == "chunk" for _, s in group):
            flags.append("COARSE_TIMESTAMPS")
        for parts in by_provider.values():
            if any(a.end_ms > b.start_ms for a, b in zip(parts, parts[1:]) if known_time(a) and known_time(b)):
                flags.append("OVERLAPPING_SEGMENTS")
                uncertain = True
        if any(s.speaker_id is None for _, s in group):
            flags.append("SPEAKER_UNCERTAIN")
        char_vote = word_vote = None
        eligible = len(texts) >= 2 and not uncertain
        if len(ordered) < 2:
            status = "INSUFFICIENT_EVIDENCE"
        elif uncertain:
            status = "UNALIGNED"
        elif missing:
            status = "MISSING_IN_ONE" if len(missing) == 1 else "MISSING_IN_MULTIPLE"
        elif len(texts) >= 3 and len(texts) == len(ordered) and len({tuple(tokens(t, 'char')) for t in texts}) == 1:
            status = "AGREED"
        elif len(texts) >= 2 and any(tokens(a, 'char') == tokens(b, 'char') for a, b in combinations(texts, 2)):
            status = "PARTIAL_AGREEMENT"
        else:
            status = "DISAGREEMENT"
        if eligible:
            try:
                char_vote = vote(texts, "char", budget)
                word_vote = vote(texts, "word", budget)
            except AlignmentLimit:
                status, eligible, char_vote, word_vote = "UNALIGNED", False, None, None
                flags.append("ALIGNMENT_LIMIT")
        auto_pass = status == "AGREED" and not any(f != "SPEAKER_UNCERTAIN" for f in flags)
        exact_support = max(Counter(tuple(tokens(text, "char")) for text in texts).values(), default=0)
        rows.append({"id": f"v{index + 1}", "start_ms": min(s.start_ms for _, s in ranged) if valid_time else None,
                     "end_ms": max(s.end_ms for _, s in ranged) if valid_time else None,
                     "status": status, "flags": sorted(set(flags)), "missing_providers": missing,
                     "candidates": candidates, "character_vote": char_vote, "word_vote": word_vote,
                     "comparable": eligible, "auto_pass": auto_pass,
                     "alignment_confidence": "LOW" if uncertain else "MEDIUM" if has_start_only else "HIGH",
                     "agreement_evidence": {"exact_text_support": exact_support, "represented_providers": len(represented),
                                            "successful_providers": len(ordered), "majority_is_not_ground_truth": True}})
    counts = Counter(row["status"] for row in rows)
    total = len(rows)
    agreed = sum(row["auto_pass"] for row in rows)
    comparable = sum(row["comparable"] for row in rows)
    duration = sum(row["end_ms"] - row["start_ms"] for row in rows if row["start_ms"] is not None)
    passed_duration = sum(row["end_ms"] - row["start_ms"] for row in rows if row["auto_pass"] and row["start_ms"] is not None)
    return {"algorithm": "time-overlap-progressive-equal-vote-v2", "provider_states": provider_states,
            "successful_providers": ordered, "glossary": list(terms), "segments": rows,
            "boundary_reconstruction": reconstruct_boundaries(
                transcripts, duration_ms=duration_ms, vad_intervals=vad_intervals,
            ),
            "summary": {"total_units": total, "comparable_units": comparable, "auto_pass_units": agreed,
                        "review_units": total - agreed, "auto_pass_rate": agreed / total if total else None,
                        "comparable_pass_rate": agreed / comparable if comparable else None,
                        "review_rate": (total - agreed) / total if total else None,
                        "timed_duration_ms": duration, "auto_pass_duration_ms": passed_duration,
                        "duration_pass_rate": passed_duration / duration if duration else None,
                        "status_counts": dict(counts)},
            "not_run": ["VAD", "curriculum_database", "diarization", "additional_asr", "human_review"]}


def analyze_run(service, project_id, job_id, run_id, user, terms, *, vad_intervals=()):
    service.jobs.access(project_id, user)
    run = service.repo.get(project_id, job_id, run_id)
    job = service.jobs.repo.get(project_id, job_id)
    if job["sha256"] != run["source_sha256"]:
        raise HTTPException(409, "음성과 전사 결과의 원본 참조가 다릅니다.")
    if run["status"] in {"QUEUED", "RUNNING"}:
        raise HTTPException(409, "실행이 끝난 뒤 비교하세요.")
    transcripts, hashes = {}, {}
    for provider, state in run["providers"].items():
        if state["status"] != "SUCCEEDED":
            continue
        result = service.read_result(run, provider)
        transcript = ProviderTranscript.model_validate(result["transcript"])
        if (transcript.provider != provider or transcript.mode != run["mode"] or result["mode"] != run["mode"]
                or run["mode"] == "live" and result.get("source_sha256") != run["source_sha256"]):
            raise HTTPException(409, "제공자 결과의 출처를 확인할 수 없습니다.")
        transcripts[provider] = transcript
        hashes[provider] = state["result_sha256"]
    duration_ms = int(job["audio"]["duration_seconds"] * 1000)
    return {**compare(
                transcripts,
                {p: s["status"] for p, s in run["providers"].items()},
                terms,
                duration_ms=duration_ms,
                vad_intervals=vad_intervals,
            ),
            "mode": run["mode"], "run_id": run_id, "source_sha256": run["source_sha256"], "result_hashes": hashes}
