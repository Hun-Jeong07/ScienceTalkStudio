import hashlib
import json

from fastapi import HTTPException

from app.providers.contracts import ProviderTranscript
from app.repositories.review import ReviewRepository
from app.services.review_undo import undo_state, redo_state
from app.services.review_metrics import review_metrics


class ReviewService:
    def __init__(self, transcription):
        self.transcription = transcription
        self.jobs = transcription.jobs
        self.repo = ReviewRepository(transcription.repo)

    def source(self, project_id, job_id, run_id, user, write=False):
        project = self.jobs.access(project_id, user, write)
        job = self.jobs.repo.get(project_id, job_id)
        run = self.transcription.repo.get(project_id, job_id, run_id)
        if run["mode"] not in {"live", "mock"} or run["providers"]["cloudflare"]["status"] != "SUCCEEDED":
            raise HTTPException(409, "완료된 Cloudflare 결과를 선택하세요.")
        result = self.transcription.read_result(run, "cloudflare")
        if (result.get("mode") != run["mode"] or job["sha256"] != run["source_sha256"]
                or run["mode"] == "live" and result.get("source_sha256") != run["source_sha256"]
                or run["mode"] == "mock" and result.get("audio_processed") is not False):
            raise HTTPException(409, "전사 원본 참조를 확인할 수 없습니다.")
        canonical = ProviderTranscript.model_validate(result["transcript"])
        if canonical.mode != run["mode"] or canonical.provider != "cloudflare":
            raise HTTPException(409, "전사 제공자 또는 실행 방식이 다릅니다.")
        segments = [{"id": s.id, "start_ms": s.start_ms, "end_ms": s.end_ms, "timestamp_source": s.timestamp_source,
                     "speaker": "화자 미지정", "original_text": s.text, "text": s.text,
                     "candidates": [{"provider": "Cloudflare Whisper", "text": s.text}], "agreement": "SINGLE_PROVIDER",
                     "status": "NEEDS_REVIEW", "revision": 1, "reviewed_by": None, "modified_by": None,
                     "updated_at": None, "reasons": []} for s in canonical.segments]
        return project, job, run, canonical, segments

    def get(self, project_id, job_id, run_id, user):
        project, job, run, canonical, segments = self.source(project_id, job_id, run_id, user)
        metadata, saved = self.repo.snapshot(run)
        active, _, revisions = self.repo.project(run, segments, metadata, saved)
        source_hash = run["providers"]["cloudflare"]["result_sha256"]
        return {"id": run_id, "project_id": project_id, "job_id": job_id, "run_id": run_id,
                "mode": run["mode"], "title": job["file_name"], "project_title": project["title"],
                "writable": project["owner_uid"] == user.uid and user.role in {"admin", "researcher"} and not project["archived"],
                "source": {"provider": canonical.provider, "model": canonical.model, "source_sha256": run["source_sha256"],
                           "result_sha256": source_hash},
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

    def history(self, project_id, job_id, run_id, user, offset=0, limit=20):
        _, _, run, _, _ = self.source(project_id, job_id, run_id, user)
        return self.repo.history(run, offset, limit)

    def export(self, project_id, job_id, run_id, user):
        transcript = self.get(project_id, job_id, run_id, user)
        transcript.pop("writable")
        transcript["export_scope"] = "server_saved"
        return transcript
