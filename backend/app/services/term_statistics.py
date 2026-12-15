"""Read-only, local Kiwi statistics over one saved review snapshot."""
from collections import Counter, defaultdict
from functools import lru_cache
from importlib.metadata import version
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, field_validator

from app.schemas.models import StrictModel
from app.services.tfidf import analyze as analyze_tfidf, group_documents
from app.services.research_analysis import cooccurrence, topic_model
from app.services.review_source import review_source_hash

NOUNS = frozenset({"NNG", "NNP", "SL", "SH"})
CONTENT = NOUNS | {"VV", "VA", "VX", "VCP", "VCN", "MAG", "MAJ", "XR"}
MAX_CHARACTERS = 50_000
MAX_SEGMENTS = 1_000
MAX_SPEAKERS = 100
MAX_TOKENS = 20_000
MAX_UNIQUE = 5_000
_slot = BoundedSemaphore(1)


class TermOptions(StrictModel):
    profile: Literal["nouns", "content"] = "nouns"
    tfidf_unit: Literal["utterance", "speaker"] = "utterance"
    topic_count: Literal[0, 2, 3, 4, 5, 6] = 0
    include_numbers: bool = Field(default=False, strict=True)
    stopwords: list[Annotated[str, Field(min_length=1, max_length=60)]] = Field(default_factory=list, max_length=100)

    @field_validator("stopwords")
    @classmethod
    def clean_stopwords(cls, values):
        if any(not value.strip() for value in values):
            raise ValueError("빈 제외어는 사용할 수 없습니다.")
        return sorted(set(value.strip() for value in values))


@lru_cache(maxsize=1)
def tokenizer():
    from kiwipiepy import Kiwi
    # Packaged model only: no remote analysis, typo correction or custom dictionary.
    return Kiwi(num_workers=1, model_type="cong", integrate_allomorph=False,
                load_default_dict=True, load_typo_dict=False, load_multi_dict=False,
                typos=None)


def engine_metadata(used):
    return {"name": "Kiwi", "version": version("kiwipiepy"),
            "model_version": version("kiwipiepy_model"), "model_type": "cong", "used": used,
            "typos": None, "normalize_coda": False, "integrate_allomorph": False,
            "lowercase": False, "unit": "form_and_pos", "rate_denominator": "included_tokens"}


def summarize(segments, options, engine):
    selected = NOUNS if options.profile == "nouns" else CONTENT
    tags = selected | ({"SN", "NR"} if options.include_numbers else set())
    stopwords = set(options.stopwords)
    global_counts, global_segments = Counter(), Counter()
    speaker_counts = defaultdict(Counter)
    speaker_segments = defaultdict(Counter)
    speaker_utterances = Counter()
    utterance_counts = []
    evidence = []
    emitted = 0
    for segment in segments:
        speaker = segment["speaker"]
        speaker_utterances[speaker] += 1
        current = Counter()
        spans = []
        unlocated = Counter()
        offsets = [0]
        for character in segment["text"]:
            offsets.append(offsets[-1] + (2 if ord(character) > 0xFFFF else 1))
        for token in engine.tokenize(segment["text"], normalize_coda=False):
            emitted += 1
            if emitted > MAX_TOKENS:
                raise HTTPException(422, "분석 형태소가 20,000개를 넘습니다. 프로젝트를 나누어 분석하세요.")
            # Retain Kiwi's POS distinctions (e.g. homographs); no case folding.
            tag = token.tag.split("-", 1)[0]
            if tag in tags and token.form not in stopwords:
                current[(token.form, tag)] += 1
                start, end = token.start, token.start + token.len
                if not 0 <= start <= end <= len(segment["text"]):
                    raise ValueError("Invalid Kiwi source span")
                if start == end:
                    unlocated[(token.form, tag)] += 1
                else:
                    spans.append({"term": token.form, "pos": tag, "start": offsets[start], "end": offsets[end]})
        global_counts.update(current)
        global_segments.update(current.keys())
        speaker_counts[speaker].update(current)
        speaker_segments[speaker].update(current.keys())
        utterance_counts.append((segment, current))
        evidence.append({"segment_id": segment["id"], "spans": spans,
                         "unlocated": [{"term": term, "pos": pos, "count": count} for (term, pos), count in sorted(unlocated.items())]})
        if len(global_counts) > MAX_UNIQUE:
            raise HTTPException(422, "서로 다른 용어가 5,000개를 넘습니다. 프로젝트를 나누어 분석하세요.")

    def rows(counts, utterances):
        total = counts.total()
        return [{"term": term, "pos": pos, "count": count,
                 "segment_count": utterances[(term, pos)],
                 "per_1000": round(count / total * 1000, 3) if total else 0}
                for (term, pos), count in sorted(counts.items(), key=lambda item: (-item[1], *item[0]))]

    tfidf = analyze_tfidf(utterance_counts, options.tfidf_unit)
    utterance_tfidf = tfidf if options.tfidf_unit == "utterance" else analyze_tfidf(utterance_counts, "utterance")
    return {"included_tokens": global_counts.total(), "emitted_tokens": emitted,
            "evidence": evidence, "cooccurrence": cooccurrence(utterance_counts),
            "similarity": {"basis": "reviewed_utterance_tfidf_cosine", "documents": utterance_tfidf["documents"]},
            "topic_model": topic_model(group_documents(utterance_counts, options.tfidf_unit), options.topic_count),
            "unique_terms": len(global_counts), "terms": rows(global_counts, global_segments),
            "speakers": [{"speaker": name, "segment_count": count,
                          "included_tokens": speaker_counts[name].total(),
                          "terms": rows(speaker_counts[name], speaker_segments[name])}
                         for name, count in sorted(speaker_utterances.items())],
            "included_pos": sorted(tags), "tfidf": tfidf}


def statistics(review, project_id, job_id, run_id, user, options):
    # Check authoritative access and source provenance before consuming the CPU slot.
    _, _, run, _, originals = review.source(project_id, job_id, run_id, user)
    metadata, saved = review.repo.snapshot(run)
    active, _, _ = review.repo.project(run, originals, metadata, saved)
    reviewed = [s for s in active if s["status"] == "REVIEWED" and s["text"].strip()]
    if (len(reviewed) > MAX_SEGMENTS or sum(len(s["text"]) for s in reviewed) > MAX_CHARACTERS
            or len({s["speaker"] for s in reviewed}) > MAX_SPEAKERS):
        raise HTTPException(422, "분석 한도: 검토 완료 1,000발화·50,000자·100화자입니다. 프로젝트를 나누어 분석하세요.")
    if not _slot.acquire(blocking=False):
        raise HTTPException(429, "다른 용어 분석이 진행 중입니다. 잠시 후 다시 실행하세요.")
    try:
        try:
            engine = tokenizer() if reviewed else None
            result = summarize(reviewed, options, engine)
            details = engine_metadata(bool(reviewed))
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, "로컬 분석기를 실행할 수 없습니다. 고정된 백엔드 의존성을 설치한 뒤 다시 실행하세요.") from exc
    finally:
        _slot.release()
    return {**result, "engine": details, "options": options.model_dump(),
            "project_id": project_id, "job_id": job_id, "run_id": run_id,
            "source_sha256": run["source_sha256"],
            "result_sha256": review_source_hash(run),
            "structure_revision": metadata.get("revision", 0),
            "segment_revisions": {s["id"]: s["revision"] for s in active},
            "reviewed_segment_ids": [s["id"] for s in reviewed],
            "scope": "server_saved_reviewed_active", "complete": True,
            "counts": {"active": len(active), "analyzed": len(reviewed),
                       "needs_review": sum(s["status"] == "NEEDS_REVIEW" for s in active),
                       "unresolved": sum(s["status"] == "UNRESOLVED" for s in active),
                       "empty_reviewed": sum(s["status"] == "REVIEWED" and not s["text"].strip() for s in active)}}
