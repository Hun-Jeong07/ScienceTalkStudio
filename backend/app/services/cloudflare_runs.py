"""비공개 원본 → 불변 고정/VAD 계획의 WAV → Cloudflare REST. 미확정 요청은 재전송하지 않는다."""
import hashlib
import json
import math
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx
from fastapi import HTTPException

from app.providers.contracts import CloudflareAdapter, GuardedHTTP, ProviderFailure, ProviderTranscript
from app.schemas.models import User, now
from app.schemas.transcription import ProviderState, TranscriptionRun
from app.services.audio_chunks import extract_chunk, offset_transcript, plan_chunks
from app.services.audio_storage import file_lock
from app.services.operations import read_ledger
from app.services.overlap_duplicates import detect as detect_duplicates
from app.services.asr_plan import create_plan, slices, request_settings


class CloudflareRuns:
    def __init__(self, service):
        self.service = service
        self.repo, self.jobs, self.storage = service.repo, service.jobs, service.storage
        self.settings = self.jobs.settings

    def enabled(self):
        return self.settings.asr_mode == "cloudflare"

    def create(self, project_id, job_id, payload, user):
        self.jobs.access(project_id, user, True)
        if not self.enabled():
            raise HTTPException(503, "Cloudflare 실제 전사가 비활성화되어 있습니다.")
        with self.storage.lock(job_id):
            job = self.jobs.repo.get(project_id, job_id)
            if job["status"] != "READY" or not job.get("audio") or not self.storage.has_original(job):
                raise HTTPException(409, "이 서버에 업로드를 완료한 음성이 필요합니다.")
            run_id = str(uuid5(NAMESPACE_URL, f"cloudflare:{project_id}:{job_id}:{user.uid}:{payload.request_id}"))
            try:
                existing = self.repo.get(project_id, job_id, run_id)
                previous = existing.get('segmentation_request') or {'strategy': 'fixed30', 'vad_mode': 1, 'plan_sha256': None}
                if previous != request_settings(payload):
                    raise HTTPException(409, "같은 요청 ID로 분할 설정을 변경할 수 없습니다.")
                return self.service.snapshot(existing)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
            if any(r["status"] in {"QUEUED", "RUNNING"} for r in self.repo.list(project_id, job_id)):
                raise HTTPException(409, "진행 중인 전사를 완료하거나 취소하세요.")
            plan = create_plan(self.jobs, job, payload.segmentation_strategy, payload.vad_mode)
            if payload.plan_sha256 and payload.plan_sha256 != plan['sha256']:
                raise HTTPException(409, "분할 계획이 바뀌었습니다. 예상량을 다시 확인하세요.")
            pieces = slices(plan, job['sha256'], math.ceil(job['audio']['duration_seconds']*1000))
            if len(pieces) > self.settings.cloudflare_daily_call_limit or sum(math.ceil((p.end_ms-p.start_ms)/1000) for p in pieces) > self.settings.cloudflare_daily_audio_seconds:
                raise HTTPException(413, "설정된 Cloudflare 일일 처리 한도보다 긴 음성입니다.")
            estimate = self.operations.preflight(user.uid, pieces)
            if not estimate['allowed_by_local_limits']:
                raise HTTPException(429, '운영 한도로 새 전사를 접수할 수 없습니다: '+estimate['reason'], headers={'Retry-After': '60'})
            providers = {key: ProviderState(status="PENDING" if key == "cloudflare" else "SKIPPED").model_dump()
                         for key in ("cloudflare", "google", "openrouter")}
            providers["cloudflare"]["total_chunks"] = len(pieces)
            timestamp = now()
            run = TranscriptionRun(id=run_id, project_id=project_id, job_id=job_id, owner_uid=user.uid,
                                   source_sha256=job["sha256"], scenario=None, mode="live", provider_charge_krw=None,
                                   segmentation_plan=plan, segmentation_request=request_settings(payload),
                                   consent=payload.consent, providers=providers, created_at=timestamp, updated_at=timestamp).model_dump()
            return self.service.snapshot(self.repo.create(run), enqueue=True)

    def owner_still_approved(self, run):
        repository = self.jobs.projects
        if hasattr(repository, "db"):
            profile = repository.db.collection("users").document(run["owner_uid"]).get().to_dict()
        else:
            with repository.lock:
                profile = repository.read().get("users", {}).get(run["owner_uid"])
        if not profile:
            raise HTTPException(403, "전사 소유자의 승인을 확인할 수 없습니다.")
        self.jobs.access(run["project_id"], User(**profile, mode=self.settings.auth_mode), True)

    def reserve(self, run, piece):
        """전송 의도를 먼저 내구 저장한다. 이미 예약된 요청은 재전송 금지."""
        account = hashlib.sha256(self.settings.cloudflare_account_id.encode()).hexdigest()[:12]
        day = datetime.now(timezone.utc).date().isoformat()
        path = self.storage.root / f".cf-{account}-{day}.json"
        key = f"{run['id']}:{piece.index}"
        intent = self.service.folder(run["job_id"], run["id"]) / f".dispatch-{piece.index:04d}"
        with file_lock(self.storage.root / ".cf-budget.lock"):
            if intent.exists():
                raise ProviderFailure("RESULT_UNCONFIRMED", uncertain=True)
            # 날짜 경계를 넘어 재시작해도 기존 예약을 찾는다.
            for previous in self.storage.root.glob(f".cf-{account}-*.json"):
                if key in read_ledger(previous)["requests"]:
                    raise ProviderFailure("RESULT_UNCONFIRMED", uncertain=True)
            ledger = read_ledger(path)
            seconds = math.ceil((piece.end_ms - piece.start_ms) / 1000)
            code = self.operations.check_local_allowance(run['owner_uid'], 1, seconds)
            if code: raise ProviderFailure(code)
            if len(ledger["requests"]) >= self.settings.cloudflare_daily_call_limit or ledger["seconds"] + seconds > self.settings.cloudflare_daily_audio_seconds:
                raise ProviderFailure("LOCAL_DAILY_LIMIT")
            # 계정/날짜가 바뀌어도 같은 실행 조각을 다시 전송하지 않는다.
            with intent.open("xb") as output:
                output.write(b"reserved")
                output.flush()
                import os
                os.fsync(output.fileno())
            ledger["requests"][key] = {'seconds': seconds, 'owner_uid': run['owner_uid']}
            ledger["seconds"] += seconds
            self.storage.check_space(4096)
            temporary = path.with_suffix("." + uuid4().hex + ".tmp")
            try:
                with temporary.open("x", encoding="utf-8") as output:
                    json.dump(ledger, output)
                    output.flush()
                    import os
                    os.fsync(output.fileno())
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    def call(self, audio):
        # 키와 원본 URL은 로그/예외 응답으로 내보내지 않는다. SDK 재시도 없음.
        if self.settings.app_env == "test":
            raise ProviderFailure("TEST_EXTERNAL_CALLS_DISABLED")
        with httpx.Client() as client:
            adapter = CloudflareAdapter(GuardedHTTP(client, allow_external=True), self.settings.cloudflare_account_id,
                                        self.settings.cloudflare_api_token.get_secret_value())
            return adapter.transcribe(audio)

    def progress(self, run, **changes):
        for _ in range(4):
            current = self.repo.get(run["project_id"], run["job_id"], run["id"])
            try:
                return self.repo.update(current, **changes)
            except HTTPException as error:
                if error.status_code != 409:
                    raise
        raise HTTPException(409, "전사 상태 갱신 충돌")

    def finish(self, run, status, provider_status, code=None):
        run = self.repo.get(run["project_id"], run["job_id"], run["id"])
        state = {**run["providers"]["cloudflare"], "status": provider_status, "error_code": code}
        return self.progress(run, status=status, providers={**run["providers"], "cloudflare": state},
                             error_code=code, cancel_requested=run["cancel_requested"] or status == "CANCELLED", completed_at=now())

    def process_locked(self, marker, run):
        folder = self.service.folder(run["job_id"], run["id"])
        # 최종 파일이 완성된 뒤 DB 갱신 전에 중단된 경우에도 다시 호출하지 않는다.
        final = folder / "cloudflare.json"
        try:
            job = self.jobs.repo.get(run['project_id'], run['job_id'])
            duration_ms = math.ceil(job['audio']['duration_seconds']*1000)
            plan = run.get('segmentation_plan')
            if not plan and (run.get('segmentation_request') or {}).get('strategy') == 'webrtc_boundary':
                raise ProviderFailure('ASR_PLAN_INVALID')
            requested = run.get('segmentation_request')
            if plan and requested and (requested['strategy'] != plan['strategy'] or
                    (requested['strategy'] == 'webrtc_boundary' and
                     (requested['plan_sha256'] != plan['sha256'] or requested['vad_mode'] != plan.get('vad_mode')))):
                raise ProviderFailure('ASR_PLAN_INVALID')
            pieces = slices(plan, run['source_sha256'], duration_ms) if plan else plan_chunks(duration_ms, overlap_ms=0)
            plan_digest = plan['sha256'] if plan else None
            if final.exists():
                data = final.read_bytes()
                envelope = json.loads(data)
                if envelope.get("mode") != "live" or envelope.get("source_sha256") != run["source_sha256"] or envelope.get("plan_sha256") != plan_digest or envelope.get("chunk_count") != len(pieces):
                    raise ProviderFailure("RESULT_PROVENANCE_INVALID", uncertain=True)
                return self.commit_success(marker, run, hashlib.sha256(data).hexdigest(), envelope["chunk_count"])
            if run["cancel_requested"] or (folder / "cancel.request").exists():
                self.finish(run, "CANCELLED", "CANCELLED")
                marker.unlink(missing_ok=True)
                return
            if not self.enabled():
                raise ProviderFailure("EXTERNAL_CALLS_DISABLED")
            self.owner_still_approved(run)
            job = self.jobs.repo.get(run["project_id"], run["job_id"])
            job = self.jobs.repo.get(run["project_id"], run["job_id"])
            original = self.storage.ensure_local(job)
            if not original.is_file():
                raise ProviderFailure("ORIGINAL_HASH_MISMATCH")
            with original.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != run["source_sha256"]:
                    raise ProviderFailure("ORIGINAL_HASH_MISMATCH")
            run = self.progress(run, status="RUNNING", error_code=None)
            chunks, segments, texts, evidence = [], [], [], []
            for piece in pieces:
                if self.service.stopped.is_set():
                    return
                run = self.repo.get(run["project_id"], run["job_id"], run["id"])
                if run["cancel_requested"] or (folder / "cancel.request").exists():
                    self.finish(run, "CANCELLED", "CANCELLED")
                    marker.unlink(missing_ok=True)
                    return
                self.owner_still_approved(run)
                target = folder / f"chunk-{piece.index:04d}.json"
                state = run["providers"]["cloudflare"]
                if target.exists():
                    envelope = json.loads(target.read_text(encoding="utf-8"))
                    if envelope.get("mode") != "live" or envelope.get("source_sha256") != run["source_sha256"] or envelope.get("piece") != piece.model_dump() or envelope.get("plan_sha256") != plan_digest:
                        raise ProviderFailure("RESULT_PROVENANCE_INVALID", uncertain=True)
                else:
                    audio_path = extract_chunk(self.storage, job, piece, self.settings.ffmpeg_path)
                    try:
                        # DB에 전송 상태를 기록한 뒤 내구성 있는 예약, 외부 전송 순서.
                        state = {**state, "status": "RUNNING", "attempts": piece.index + 1}
                        run = self.progress(run, providers={**run["providers"], "cloudflare": state})
                        self.reserve(run, piece)
                        run = self.progress(run, external_asr_calls=piece.index + 1, audio_processed=True)
                        raw, transcript = self.call(audio_path.read_bytes())
                        envelope = {"mode": "live", "audio_processed": True, "source_sha256": run["source_sha256"],
                                    "piece": piece.model_dump(), "plan_sha256": plan_digest, "raw": raw,
                                    "transcript": offset_transcript(transcript, piece).model_dump()}
                        self.service.write_result(run, f"chunk-{piece.index:04d}", envelope)
                    finally:
                        audio_path.unlink(missing_ok=True)
                transcript = ProviderTranscript.model_validate(envelope["transcript"])
                chunks.append({"piece": piece.model_dump(), "response": envelope["raw"]})
                texts.append(transcript.text)
                segments.extend(transcript.segments)
                evidence.append({"piece": piece.model_dump(), "segments": [s.model_dump() for s in transcript.segments]})
                state = {**run["providers"]["cloudflare"], "completed_chunks": piece.index + 1}
                run = self.progress(run, providers={**run["providers"], "cloudflare": state}, external_asr_calls=piece.index + 1, audio_processed=True)
            combined = ProviderTranscript(provider="cloudflare", model=CloudflareAdapter.model, mode="live", language="ko",
                                          text="\n".join(texts), segments=segments)
            overlap = detect_duplicates(evidence, with_meta=True)
            envelope = {"mode": "live", "audio_processed": True, "source_sha256": run["source_sha256"], "chunk_count": len(pieces),
                        "plan_sha256": plan_digest, "segmentation_plan": plan,
                        "overlap_review": {"algorithm_version": 2, "candidates": overlap["items"],
                                           "scan": {k:v for k,v in overlap.items() if k!="items"}, "automatically_removed": False},
                        "raw": {"chunks": chunks}, "transcript": combined.model_dump()}
            digest = self.service.write_result(run, "cloudflare", envelope)
            self.commit_success(marker, run, digest, len(pieces))
        except ProviderFailure as error:
            self.finish(run, "FAILED", "UNKNOWN" if error.uncertain else "FAILED", error.code)
            marker.unlink(missing_ok=True)
        except HTTPException as error:
            # 권한 철회·분할 오류는 외부 전송 없이 종료. 저장 오류는 큐를 남겨 복구.
            if error.status_code not in {403, 404, 422}:
                raise
            self.finish(run, "FAILED", "FAILED", "ACCESS_OR_AUDIO_INVALID")
            marker.unlink(missing_ok=True)

    def commit_success(self, marker, run, digest, count):
        current = self.repo.get(run["project_id"], run["job_id"], run["id"])
        cancelled = current["cancel_requested"] or (marker.parent / "cancel.request").exists()
        state = {**current["providers"]["cloudflare"], "status": "SUCCEEDED", "error_code": None,
                 "result_run_id": run["id"], "result_sha256": digest, "completed_chunks": count}
        self.progress(current, status="CANCELLED" if cancelled else "SUCCEEDED", cancel_requested=cancelled,
                      error_code=None, providers={**current["providers"], "cloudflare": state},
                      external_asr_calls=count, audio_processed=True, completed_at=now())
        marker.unlink(missing_ok=True)
