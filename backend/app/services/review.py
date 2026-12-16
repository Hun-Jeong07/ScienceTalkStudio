import hashlib
import json
from collections import Counter

from fastapi import HTTPException

from app.providers.contracts import RESULT_PROVIDERS, ProviderTranscript
from app.repositories.review import ReviewRepository
from app.schemas.models import CanonicalSegment
from app.services.validation import analyze_run, review_priority
from app.services.review_undo import undo_state, redo_state
from app.services.review_metrics import review_metrics
from app.services.review_source import anchor_provider, evidence_hash, review_source_hash, successful_providers
from app.services.clova_alignment import build_clova_alignment, split_clova_rows
from app.schemas.models import now


class ReviewService:
    def __init__(self, transcription):
        self.transcription = transcription
        self.jobs = transcription.jobs
        self.repo = ReviewRepository(transcription.repo)

    def source(self, project_id, job_id, run_id, user, write=False):
        project = self.jobs.access(project_id, user, write)
        job = self.jobs.repo.get(project_id, job_id)
        run = self.transcription.repo.get(project_id, job_id, run_id)
        if run["mode"] not in {"live", "mock"}:
            raise HTTPException(409, "지원하는 전사 실행이 아닙니다.")
        anchor = anchor_provider(run)
        result = self.transcription.read_result(run, anchor)
        if (result.get("mode") != run["mode"] or job["sha256"] != run["source_sha256"]
                or run["mode"] == "live" and result.get("source_sha256") != run["source_sha256"]
                or run["mode"] == "mock" and result.get("audio_processed") is not False):
            raise HTTPException(409, "전사 원본 참조를 확인할 수 없습니다.")
        canonical = ProviderTranscript.model_validate(result["transcript"])
        if canonical.mode != run["mode"] or canonical.provider != anchor:
            raise HTTPException(409, "전사 제공자 또는 실행 방식이 다릅니다.")
        succeeded = successful_providers(run)
        metadata, saved = self.repo.snapshot(run)
        keep_anchor_ids = bool({segment.id for segment in canonical.segments}.intersection(saved))
        if len(succeeded) >= 2 and (run["mode"] == "live" or "clova" in succeeded):
            report = analyze_run(self.transcription, project_id, job_id, run_id, user, ())
            if keep_anchor_ids:
                return project, job, run, canonical, self.anchor_segments(canonical, report, anchor)
            segments = [self.consensus_segment(row, anchor) for row in report["segments"]]
            canonical = ProviderTranscript(
                provider="consensus",
                model="multi-source-review-v2",
                mode=run["mode"],
                language="ko",
                text="\n".join(segment["text"] for segment in segments),
                segments=[CanonicalSegment(
                    id=segment["id"], start_ms=segment["start_ms"], end_ms=segment["end_ms"],
                    text=segment["text"], speaker_id=segment["speaker_id"], speaker_label=segment["speaker"],
                    timestamp_source=segment["timestamp_source"],
                ) for segment in segments],
            )
            return project, job, run, canonical, segments
        segments = [{"id": s.id, "start_ms": s.start_ms, "end_ms": s.end_ms, "timestamp_source": s.timestamp_source,
                     "speaker_id": f"{anchor}:{s.speaker_id}" if s.speaker_id and not s.speaker_id.startswith(anchor + ":") else s.speaker_id,
                     "speaker": s.speaker_label or (f"발화자 {s.speaker_id}" if s.speaker_id else "화자 미지정"),
                     "original_text": s.text, "text": s.text,
                     "candidates": [{"provider": RESULT_PROVIDERS[anchor], "text": s.text}], "agreement": "SINGLE_PROVIDER",
                     "status": "NEEDS_REVIEW", "revision": 1, "reviewed_by": None, "modified_by": None,
                     "updated_at": None, "reasons": [],
                     **self._single_provider_priority(s)} for s in canonical.segments]
        return project, job, run, canonical, segments

    @staticmethod
    def _single_provider_priority(segment):
        flags = []
        if segment.speaker_id is None:
            flags.append("SPEAKER_UNCERTAIN")
        if segment.timestamp_source == "chunk":
            flags.append("COARSE_TIMESTAMPS")
        if segment.start_ms is not None and segment.end_ms is None:
            flags.append("START_ONLY_TIMESTAMPS")
        triage = review_priority({"status": "INSUFFICIENT_EVIDENCE", "flags": flags,
                                  "start_ms": segment.start_ms, "end_ms": segment.end_ms})
        return {"priority_score": triage["score"], "priority": triage["level"],
                "priority_reasons": triage["reasons"], "priority_reason_labels": triage["reason_labels"],
                "review_dimensions": triage["dimensions"]}

    @staticmethod
    def anchor_segments(canonical, report, anchor):
        """Attach new evidence without changing an already edited base transcript."""
        rows_by_source = {}
        for row in report["segments"]:
            source_ids = {
                segment["id"]
                for candidate in row["candidates"] if candidate["provider"] == anchor
                for segment in candidate.get("segments", [])
            }
            for source_id in source_ids:
                rows_by_source.setdefault(source_id, []).append(row)
        result = []
        for segment in canonical.segments:
            rows = rows_by_source.get(segment.id, [])
            candidates = []
            for row in rows:
                for candidate in row["candidates"]:
                    value = {"provider": RESULT_PROVIDERS.get(candidate["provider"], candidate["provider"]), "text": candidate["text"]}
                    if value not in candidates:
                        candidates.append(value)
            if not candidates:
                candidates = [{"provider": RESULT_PROVIDERS[anchor], "text": segment.text}]
            row = rows[0] if len(rows) == 1 else None
            agreement = row["status"] if row and row["status"] in {"AGREED", "PARTIAL_AGREEMENT", "DISAGREEMENT"} else "SINGLE_PROVIDER"
            speaker_id = segment.speaker_id
            if speaker_id and not speaker_id.startswith(anchor + ":"):
                speaker_id = f"{anchor}:{speaker_id}"
            fallback = ReviewService._single_provider_priority(segment)
            result.append({
                "id": segment.id, "start_ms": segment.start_ms, "end_ms": segment.end_ms,
                "timestamp_source": segment.timestamp_source, "speaker_id": speaker_id,
                "speaker": segment.speaker_label or (f"발화자 {segment.speaker_id}" if segment.speaker_id else "화자 미지정"),
                "original_text": segment.text, "text": segment.text, "candidates": candidates,
                "agreement": agreement, "status": "NEEDS_REVIEW", "revision": 1,
                "reviewed_by": None, "modified_by": None, "updated_at": None,
                "reasons": sorted({flag for item in rows for flag in item.get("flags", [])}),
                "alignment_confidence": row.get("alignment_confidence", "LOW") if row else "LOW",
                "agreement_evidence": row.get("agreement_evidence", {}) if row else {},
                "agreement_detail": row.get("agreement_detail", {}) if row else {},
                "automatic_asr_agreement": row.get("automatic_asr_agreement", {}) if row else {},
                "automatic_char_vote": row.get("automatic_char_vote") if row else None,
                "automatic_word_vote": row.get("automatic_word_vote") if row else None,
                "priority_score": row.get("priority_score", fallback["priority_score"]) if row else fallback["priority_score"],
                "priority": row.get("priority", fallback["priority"]) if row else fallback["priority"],
                "priority_reasons": row.get("priority_reasons", fallback["priority_reasons"]) if row else fallback["priority_reasons"],
                "priority_reason_labels": row.get("priority_reason_labels", fallback["priority_reason_labels"]) if row else fallback["priority_reason_labels"],
                "review_dimensions": row.get("review_dimensions", fallback["review_dimensions"]) if row else fallback["review_dimensions"],
            })
        return result

    @staticmethod
    def consensus_segment(row, anchor):
        candidates = [
            {"provider": RESULT_PROVIDERS.get(candidate["provider"], candidate["provider"]), "text": candidate["text"]}
            for candidate in row["candidates"]
        ]
        anchor_candidate = next((candidate for candidate in row["candidates"] if candidate["provider"] == anchor and candidate["text"].strip()), None)
        selected = anchor_candidate["text"] if anchor_candidate else next((candidate["text"] for candidate in row["candidates"] if candidate["text"].strip()), "")
        speaker_source = next((candidate for provider in ("clova", "google", anchor) for candidate in row["candidates"]
                               if candidate["provider"] == provider and any(s.get("speaker_id") for s in candidate.get("segments", []))), None)
        speaker_segments = (speaker_source or {}).get("segments", [])
        labels = [s.get("speaker_id") for s in speaker_segments if isinstance(s.get("speaker_id"), str) and s["speaker_id"].strip()]
        speaker_id = Counter(labels).most_common(1)[0][0] if labels else None
        if speaker_id and speaker_source["provider"] != "clova" and not speaker_id.startswith(speaker_source["provider"] + ":"):
            speaker_id = f"{speaker_source['provider']}:{speaker_id}"
        display_labels = [s.get("speaker_label") for s in speaker_segments if s.get("speaker_id") in labels and isinstance(s.get("speaker_label"), str)]
        speaker = Counter(display_labels).most_common(1)[0][0] if display_labels else (f"발화자 {labels[0]}" if labels else "화자 미지정")
        agreement = row["status"] if row["status"] in {"AGREED", "PARTIAL_AGREEMENT", "DISAGREEMENT"} else "DISAGREEMENT"
        return {
            "id": row["id"], "start_ms": row["start_ms"], "end_ms": row["end_ms"],
            "timestamp_source": "provider" if row["start_ms"] is not None else "unknown",
            "speaker_id": speaker_id, "speaker": speaker, "original_text": selected, "text": selected,
            "candidates": candidates, "agreement": agreement,
            "status": "NEEDS_REVIEW", "revision": 1, "reviewed_by": None,
            "modified_by": None, "updated_at": None, "reasons": row.get("flags", []),
            "alignment_confidence": row.get("alignment_confidence", "LOW"),
            "agreement_evidence": row.get("agreement_evidence", {}),
            "agreement_detail": row.get("agreement_detail", {}),
            "automatic_asr_agreement": row.get("automatic_asr_agreement", {}),
            "automatic_char_vote": row.get("automatic_char_vote"),
            "automatic_word_vote": row.get("automatic_word_vote"),
            "priority_score": row.get("priority_score", 0), "priority": row.get("priority", "low"),
            "priority_reasons": row.get("priority_reasons", []),
            "priority_reason_labels": row.get("priority_reason_labels", []),
            "review_dimensions": row.get("review_dimensions", {"transcript": "UNCERTAIN", "speaker": "CANDIDATE", "boundary": "MISSING", "researcher": "UNCONFIRMED"}),
        }

    def get(self, project_id, job_id, run_id, user):
        project, job, run, canonical, segments = self.source(project_id, job_id, run_id, user)
        metadata, saved = self.repo.snapshot(run)
        active, _, revisions = self.repo.project(run, segments, metadata, saved)
        source_hash = review_source_hash(run)
        return {"id": run_id, "project_id": project_id, "job_id": job_id, "run_id": run_id,
                "mode": run["mode"], "title": job["file_name"], "project_title": project["title"],
                "writable": project["owner_uid"] == user.uid and user.role in {"admin", "researcher"} and not project["archived"],
                "source": {"provider": canonical.provider, "model": canonical.model, "source_sha256": run["source_sha256"],
                           "result_sha256": source_hash, "evidence_sha256": evidence_hash(run),
                           "result_hashes": {key: run["providers"][key]["result_sha256"] for key in successful_providers(run)}},
                "audio": {**job['audio'], 'stream_bitrate_bps': job['audio'].get('stream_bitrate_bps'),
                          'container_bitrate_bps': job['audio'].get('container_bitrate_bps'),
                          "size_bytes": job["size_bytes"], 'participant_count': job.get('participant_count')},
                "structure_revision": metadata.get("revision", 0), "all_segment_revisions": revisions,
                "structure_undo": undo_state(self.repo, run, metadata, saved),
                "structure_redo": redo_state(self.repo, run, metadata, saved),
                "segments": active, "edits": [], "review_metrics": review_metrics(active, job["audio"]["duration_seconds"])}

    def save(self, project_id, job_id, run_id, segment_id, payload, user):
        _, job, run, _, segments = self.source(project_id, job_id, run_id, user, write=True)
        metadata, saved = self.repo.snapshot(run)
        _, bases, _ = self.repo.project(run, segments, metadata, saved)
        base = bases.get(segment_id)
        if base is None:
            raise HTTPException(404, "발화를 찾을 수 없습니다.")
        if payload.timing is not None and payload.timing.end_ms is not None and payload.timing.end_ms > int(job["audio"]["duration_seconds"] * 1000):
            raise HTTPException(422, "종료 시각이 원본 음성 길이를 넘습니다.")
        fingerprint = hashlib.sha256(json.dumps(payload.model_dump(mode="json", exclude={"request_id"}, exclude_none=True), ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return self.repo.save(run, base, payload, user, fingerprint)

    def rename_speaker(self, project_id, job_id, run_id, payload, user):
        _, _, run, _, originals = self.source(project_id, job_id, run_id, user, write=True)
        request_id = str(payload.request_id)
        fingerprint = hashlib.sha256(json.dumps(
            payload.model_dump(mode="json", exclude={"request_id"}), ensure_ascii=False, sort_keys=True
        ).encode()).hexdigest()
        previous = self.repo.event(run, request_id)
        if previous:
            if (previous.get("operation") != "RENAME_SPEAKER" or previous.get("editor_uid") != user.uid
                    or previous.get("fingerprint") != fingerprint):
                raise HTTPException(409, "이미 처리되었거나 다른 화자 변경 요청입니다.")
            return self.get(project_id, job_id, run_id, user)
        metadata, saved = self.repo.snapshot(run)
        active, bases, _ = self.repo.project(run, originals, metadata, saved)
        targets = [segment for segment in active if (
            segment.get("speaker_id") == payload.speaker_id if payload.speaker_id else segment["speaker"] == payload.from_speaker
        )]
        expected = {segment["id"]: segment["revision"] for segment in targets}
        if not targets:
            raise HTTPException(404, "같은 화자로 표시된 발화를 찾을 수 없습니다.")
        if expected != payload.segment_revisions:
            raise HTTPException(409, "화자 발화가 변경되었습니다. 저장본을 다시 불러오세요.")
        self.repo.rename_speaker(
            run, bases, targets, payload.from_speaker, payload.to_speaker, payload.speaker_id,
            request_id, user, fingerprint, metadata.get("revision", 0),
        )
        return self.get(project_id, job_id, run_id, user)

    def speaker_identity_preview(self, project_id, job_id, run_id, payload, user):
        _, _, run, _, originals = self.source(project_id, job_id, run_id, user)
        metadata, saved = self.repo.snapshot(run)
        active, _, _ = self.repo.project(run, originals, metadata, saved)
        source = payload.source_speaker_id
        targets = [s for s in active if s.get("speaker_id") == source]
        if payload.operation == "SPLIT":
            selected = set(payload.segment_ids or [])
            targets = [s for s in targets if s["id"] in selected]
        return {"operation": payload.operation, "source_speaker_id": source,
                "target_speaker_id": payload.target_speaker_id,
                "affected_segment_ids": [s["id"] for s in targets], "affected_count": len(targets),
                "can_apply": bool(targets) and source != payload.target_speaker_id,
                "originals_unchanged": True}

    def change_speaker_identity(self, project_id, job_id, run_id, payload, user):
        _, _, run, _, originals = self.source(project_id, job_id, run_id, user, write=True)
        metadata, saved = self.repo.snapshot(run)
        active, bases, _ = self.repo.project(run, originals, metadata, saved)
        source = payload.source_speaker_id
        targets = [s for s in active if s.get("speaker_id") == source]
        if payload.operation == "SPLIT":
            selected = set(payload.segment_ids or [])
            targets = [s for s in targets if s["id"] in selected]
        if not targets:
            raise HTTPException(404, "변경할 화자 발화를 찾을 수 없습니다.")
        if source == payload.target_speaker_id:
            raise HTTPException(422, "원본과 새 화자 ID가 같을 수 없습니다.")
        expected = {s["id"]: s["revision"] for s in targets}
        if expected != payload.segment_revisions:
            raise HTTPException(409, "화자 발화가 변경되었습니다. 저장본을 다시 불러오세요.")
        fingerprint = hashlib.sha256(json.dumps(payload.model_dump(mode="json", exclude={"request_id"}), sort_keys=True).encode()).hexdigest()
        self.repo.change_speaker_ids(run, bases, targets, source, payload.target_speaker_id,
                                     f"SPEAKER_ID_{payload.operation}", str(payload.request_id), user, fingerprint)
        result = self.get(project_id, job_id, run_id, user)
        result["speaker_identity_event_id"] = str(payload.request_id)
        return result

    def replay_speaker_identity(self, project_id, job_id, run_id, payload, user, direction):
        _, _, run, _, originals = self.source(project_id, job_id, run_id, user, write=True)
        target = self.repo.event(run, str(payload.target_event_id))
        if not target or target.get("operation") not in {"SPEAKER_ID_MERGE", "SPEAKER_ID_SPLIT"}:
            raise HTTPException(409, "선택한 화자 ID 변경 이력을 실행할 수 없습니다.")
        metadata, saved = self.repo.snapshot(run)
        _, bases, _ = self.repo.project(run, originals, metadata, saved)
        fingerprint = hashlib.sha256(json.dumps({"direction": direction, "target_event_id": str(payload.target_event_id), "segment_revisions": payload.segment_revisions}, sort_keys=True).encode()).hexdigest()
        self.repo.replay_speaker_ids(run, bases, target, str(payload.request_id), user, fingerprint, payload.segment_revisions, direction)
        result = self.get(project_id, job_id, run_id, user)
        result["speaker_identity_event_id"] = str(payload.request_id)
        result["speaker_identity_replay_of"] = str(payload.target_event_id)
        return result

    def history(self, project_id, job_id, run_id, user, offset=0, limit=20):
        _, _, run, _, _ = self.source(project_id, job_id, run_id, user)
        return self.repo.history(run, offset, limit)

    def _clova_alignment(self, run):
        if run.get("providers", {}).get("clova", {}).get("status") != "SUCCEEDED":
            return {"status": "NOT_AVAILABLE", "sentences": [], "matches": [], "manual": self.repo.clova_manual_matches(run)}
        result = self.transcription.read_result(run, "clova")
        raw = result.get("raw", {})
        rows = raw.get("sentence_records", [])
        if not rows:
            transcript = ProviderTranscript.model_validate(result["transcript"])
            rows = [{"row": index + 1, "speaker": segment.speaker_label,
                     "speaker_id": segment.speaker_id, "start_ms": segment.start_ms,
                     "text": segment.text} for index, segment in enumerate(transcript.segments)]
        transcripts = {}
        for provider, state in run.get("providers", {}).items():
            if state.get("status") != "SUCCEEDED":
                continue
            try:
                item = self.transcription.read_result(run, provider)
                transcripts[provider] = ProviderTranscript.model_validate(item["transcript"])
            except (HTTPException, ValueError):
                continue
        alignment = build_clova_alignment(transcripts, rows)
        manual = self.repo.clova_manual_matches(run)
        links = manual.get("links", {})
        if links:
            valid_sentence_ids = {sentence["id"] for sentence in alignment["sentences"]}
            valid_segment_ids = {axis["id"] for axis in alignment["common_time_axis"]}
            manual_matches = []
            for sentence_id, axis_ids in links.items():
                if sentence_id not in valid_sentence_ids:
                    continue
                for axis_id in axis_ids:
                    if axis_id in valid_segment_ids:
                        manual_matches.append({"sentence_id": sentence_id, "status": "MANUAL_LINKED",
                                               "axis_ids": [axis_id], "relation": "MANUAL",
                                               "evidence": ["RESEARCHER_APPROVED"]})
            alignment["matches"] = [item for item in alignment["matches"] if item["sentence_id"] not in links]
            alignment["matches"].extend(manual_matches)
        alignment["manual"] = manual
        alignment["status"] = "AVAILABLE"
        alignment["unlinked_sentence_ids"] = [sentence["id"] for sentence in alignment["sentences"]
                                               if not any(item["sentence_id"] == sentence["id"] for item in alignment["matches"])]
        return alignment

    def clova_matches(self, project_id, job_id, run_id, user):
        _, _, run, _, _ = self.source(project_id, job_id, run_id, user)
        return self._clova_alignment(run)

    def save_clova_matches(self, project_id, job_id, run_id, payload, user):
        _, _, run, _, _ = self.source(project_id, job_id, run_id, user, write=True)
        alignment = self._clova_alignment(run)
        sentence_ids = {item["id"] for item in alignment.get("sentences", [])}
        axis_ids = {item["id"] for item in alignment.get("common_time_axis", [])}
        if any(sentence_id not in sentence_ids for sentence_id in payload.links):
            raise HTTPException(422, "존재하지 않는 CLOVA 문장이 포함되어 있습니다.")
        if any(axis_id not in axis_ids for values in payload.links.values() for axis_id in values):
            raise HTTPException(422, "존재하지 않는 발화 축이 포함되어 있습니다.")
        if any(sentence_id not in sentence_ids for sentence_id in payload.unlinked_sentence_ids):
            raise HTTPException(422, "존재하지 않는 미정렬 문장이 포함되어 있습니다.")
        fingerprint = hashlib.sha256(json.dumps(payload.model_dump(mode="json", exclude={"request_id"}), ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        saved = self.repo.save_clova_manual_matches(run, payload, user, fingerprint, review_source_hash(run))
        run = self.transcription.repo.get(project_id, job_id, run_id)
        result = self._clova_alignment(run)
        result["manual"] = saved
        return result

    def quality(self, project_id, job_id, run_id, user):
        transcript = self.get(project_id, job_id, run_id, user)
        segments = transcript["segments"]
        integrity = []
        review = []
        info = [{"code": "SEGMENT_COUNT", "count": len(segments)}]
        previous_end = None
        for segment in segments:
            start, end = segment.get("start_ms"), segment.get("end_ms")
            if start is None or end is None:
                integrity.append({"code": "MISSING_TIMING", "segment_id": segment["id"]})
            elif end <= start:
                integrity.append({"code": "ZERO_OR_REVERSED_TIMING", "segment_id": segment["id"]})
            if previous_end is not None and start is not None and start < previous_end:
                review.append({"code": "OVERLAPPING_SEGMENT", "segment_id": segment["id"]})
            if end is not None:
                previous_end = max(previous_end or end, end)
            if not segment.get("speaker_id") or segment.get("speaker") == "화자 미지정":
                review.append({"code": "SPEAKER_UNASSIGNED", "segment_id": segment["id"]})
            if segment.get("status") != "REVIEWED":
                review.append({"code": "RESEARCHER_UNCONFIRMED", "segment_id": segment["id"]})
            if segment.get("priority") == "high" and segment.get("status") != "REVIEWED":
                review.append({"code": "HIGH_PRIORITY_UNREVIEWED", "segment_id": segment["id"]})
            if "OVERLAPPING_SEGMENTS" in segment.get("reasons", []):
                review.append({"code": "OVERLAP_REVIEW", "segment_id": segment["id"]})
        clova = self.clova_matches(project_id, job_id, run_id, user)
        unlinked = clova.get("unlinked_sentence_ids", [])
        if unlinked:
            review.append({"code": "CLOVA_UNALIGNED", "count": len(unlinked), "sentence_ids": unlinked})
        return {"checked_at": now(), "finalized": not integrity and not review,
                "can_export": True, "categories": {"integrity_errors": integrity,
                "researcher_review_recommended": review, "informational": info},
                "counts": {"integrity_errors": len(integrity), "review_recommended": len(review), "informational": len(info)}}

    def export(self, project_id, job_id, run_id, user):
        transcript = self.get(project_id, job_id, run_id, user)
        transcript.pop("writable")
        transcript["export_scope"] = "server_saved"
        return transcript
