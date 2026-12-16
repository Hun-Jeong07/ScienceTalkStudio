"""Cloudflare·Google에 독립 전송하고 제공자별 원문을 불변 저장한다.

OpenRouter remains readable as a legacy ProviderKey, but is explicitly skipped
for newly-created live runs so a 402 cannot turn the new two-provider run into
an artificial PARTIAL result.
"""
import hashlib
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from uuid import NAMESPACE_URL, uuid5

import httpx
from fastapi import HTTPException

from app.providers.contracts import (
    CloudflareAdapter,
    GoogleRecognizeAdapter,
    GuardedHTTP,
    ProviderFailure,
    ProviderTranscript,
)
from app.schemas.models import User, now
from app.schemas.transcription import ProviderState, TranscriptionRun
from app.services.asr_plan import create_plan, request_settings, slices
from app.services.audio_chunks import extract_chunk, offset_transcript

ACTIVE_PROVIDER_KEYS = ("cloudflare", "google")
CHUNK_CONCURRENCY = 3
MODELS = {
    "cloudflare": CloudflareAdapter.model,
    "google": GoogleRecognizeAdapter.model,
    # Legacy display metadata only.  It is never dispatched by this service.
    "openrouter": "qwen3-asr (legacy)",
}


def log_provider_failure(provider, run_id, chunk_index, error):
    print(
        json.dumps(
            {
                "provider": provider,
                "run_id": run_id,
                "chunk_index": chunk_index,
                "error_code": error.code,
                "http_status": error.http_status,
                "failure_stage": error.failure_stage,
            },
            separators=(",", ":"),
            allow_nan=False,
        ),
        flush=True,
    )


class MultiASRRuns:
    def __init__(self, service):
        self.service = service
        self.repo, self.jobs, self.storage = service.repo, service.jobs, service.storage
        self.settings = self.jobs.settings
        self._google_credentials = None
        self._google_credentials_lock = threading.Lock()
        self.storage_lock = service.storage_lock
        self.progress_lock = threading.Lock()

    def enabled(self):
        return self.settings.asr_mode == "multi"

    def create(self, project_id, job_id, payload, user):
        self.jobs.access(project_id, user, True)
        if not self.enabled():
            raise HTTPException(503, "Cloudflare·Google 실제 전사가 비활성화되어 있습니다.")
        with self.storage.lock(job_id):
            job = self.jobs.repo.get(project_id, job_id)
            if job["status"] != "READY" or not job.get("audio") or not self.storage.has_original(job):
                raise HTTPException(409, "이 서버에 업로드를 완료한 음성이 필요합니다.")
            run_id = str(uuid5(NAMESPACE_URL, f"multi-asr:{project_id}:{job_id}:{user.uid}:{payload.request_id}"))
            try:
                existing = self.repo.get(project_id, job_id, run_id)
                previous = existing.get("segmentation_request") or {"strategy": "fixed30", "vad_mode": 1, "plan_sha256": None}
                if previous != request_settings(payload):
                    raise HTTPException(409, "같은 요청 ID로 분할 설정을 변경할 수 없습니다.")
                return self.service.snapshot(existing)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
            if any(item["status"] in {"QUEUED", "RUNNING"} for item in self.repo.list(project_id, job_id)):
                raise HTTPException(409, "진행 중인 전사를 완료하거나 취소하세요.")
            plan = create_plan(self.jobs, job, payload.segmentation_strategy, payload.vad_mode)
            if payload.plan_sha256 and payload.plan_sha256 != plan["sha256"]:
                raise HTTPException(409, "분할 계획이 바뀌었습니다. 예상량을 다시 확인하세요.")
            pieces = slices(plan, job["sha256"], math.ceil(job["audio"]["duration_seconds"] * 1000))
            seconds = sum(math.ceil((piece.end_ms - piece.start_ms) / 1000) for piece in pieces)
            if len(pieces) > self.settings.cloudflare_daily_call_limit or seconds > self.settings.cloudflare_daily_audio_seconds:
                raise HTTPException(413, "설정된 제공자별 처리 한도보다 긴 음성입니다.")
            providers = {key: ProviderState(total_chunks=len(pieces)).model_dump() for key in ACTIVE_PROVIDER_KEYS}
            # Keep the legacy shape for existing clients/reports. SKIPPED is
            # not a failure and is excluded from completion status calculation.
            providers["openrouter"] = ProviderState(
                status="SKIPPED", error_code="PROVIDER_DISABLED", total_chunks=len(pieces)
            ).model_dump()
            timestamp = now()
            run = TranscriptionRun(
                id=run_id,
                project_id=project_id,
                job_id=job_id,
                owner_uid=user.uid,
                source_sha256=job["sha256"],
                scenario=None,
                mode="live",
                provider_charge_krw=None,
                segmentation_plan=plan,
                segmentation_request=request_settings(payload),
                consent=payload.consent,
                providers=providers,
                created_at=timestamp,
                updated_at=timestamp,
            ).model_dump()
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

    def progress(
        self,
        run,
        *,
        provider_updates=None,
        provider_max_updates=None,
        external_asr_calls_delta=0,
        **changes,
    ):
        for _ in range(8):
            with self.progress_lock:
                current = self.repo.get(run["project_id"], run["job_id"], run["id"])
                updates = {**changes}
                if provider_updates is not None or provider_max_updates is not None:
                    providers = {key: dict(value) for key, value in current["providers"].items()}
                    for provider, values in (provider_updates or {}).items():
                        providers[provider] = {**providers[provider], **values}
                    for provider, values in (provider_max_updates or {}).items():
                        providers[provider] = {
                            **providers[provider],
                            **{
                                field: max(providers[provider][field], value)
                                for field, value in values.items()
                            },
                        }
                    updates["providers"] = providers
                if external_asr_calls_delta:
                    updates["external_asr_calls"] = current["external_asr_calls"] + external_asr_calls_delta
                try:
                    return self.repo.update(current, **updates)
                except HTTPException as error:
                    if error.status_code != 409:
                        raise
        raise HTTPException(409, "전사 상태 갱신 충돌")

    def reserve(self, run, provider, piece):
        """호출 전에 전송 의도를 저장하여 프로세스 재시작 시 중복 전송을 막는다."""
        if not self.storage.reserve_dispatch(run["job_id"], run["id"], provider, piece.index):
            raise ProviderFailure("RESULT_UNCONFIRMED", uncertain=True) from None

    def google_token(self):
        try:
            import google.auth
            from google.auth.transport.requests import Request
            with self._google_credentials_lock:
                credentials = self._google_credentials
                if credentials is None:
                    credentials, _ = google.auth.default(
                        scopes=["https://www.googleapis.com/auth/cloud-platform"],
                        quota_project_id=self.settings.google_cloud_project,
                    )
                    self._google_credentials = credentials
                if not credentials.valid:
                    credentials.refresh(Request())
                if not credentials.token:
                    raise RuntimeError()
                return credentials.token
        except Exception:
            raise ProviderFailure("GOOGLE_ADC_UNAVAILABLE") from None

    def call(self, provider, audio):
        if self.settings.app_env == "test":
            raise ProviderFailure("TEST_EXTERNAL_CALLS_DISABLED")
        with httpx.Client() as client:
            guarded = GuardedHTTP(client, allow_external=True)
            if provider == "cloudflare":
                adapter = CloudflareAdapter(
                    guarded,
                    self.settings.cloudflare_account_id,
                    self.settings.cloudflare_api_token.get_secret_value(),
                )
            elif provider == "google":
                adapter = GoogleRecognizeAdapter(
                    guarded,
                    self.settings.google_cloud_project,
                    self.settings.google_cloud_location,
                    self.google_token(),
                )
            else:
                # Retain the adapter import for old result/contract support,
                # but never dispatch a new live OpenRouter request.
                raise ProviderFailure("PROVIDER_DISABLED")
            return adapter.transcribe(audio)

    def validate_source(self, run):
        job = self.jobs.repo.get(run["project_id"], run["job_id"])
        original = self.storage.ensure_local(job)
        if not original.is_file():
            raise ProviderFailure("ORIGINAL_HASH_MISMATCH")
        with original.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != run["source_sha256"]:
                raise ProviderFailure("ORIGINAL_HASH_MISMATCH")

    def process_provider_chunk(
        self,
        run,
        provider,
        piece,
        plan_digest,
        job,
        storage_lock,
        stop_event,
        completed_indices,
        completed_lock,
    ):
        folder = self.service.folder(run["job_id"], run["id"])
        if stop_event.is_set():
            return None
        current = self.repo.get(run["project_id"], run["job_id"], run["id"])
        if current["cancel_requested"] or (folder / "cancel.request").exists():
            raise ProviderFailure("RUN_CANCELLED")
        self.owner_still_approved(current)
        target = folder / f"{provider}-chunk-{piece.index:04d}.json"
        dispatched = False
        if target.exists():
            envelope = json.loads(target.read_text(encoding="utf-8"))
            if (envelope.get("source_sha256") != run["source_sha256"]
                    or envelope.get("piece") != piece.model_dump()
                    or envelope.get("plan_sha256") != plan_digest):
                raise ProviderFailure("RESULT_PROVENANCE_INVALID", uncertain=True)
        else:
            if stop_event.is_set():
                return None
            with storage_lock:
                current = self.repo.get(run["project_id"], run["job_id"], run["id"])
                if current["cancel_requested"] or (folder / "cancel.request").exists():
                    raise ProviderFailure("RUN_CANCELLED")
                if stop_event.is_set():
                    return None
                audio_path = extract_chunk(self.storage, job, piece, self.settings.ffmpeg_path)
            try:
                current = self.repo.get(run["project_id"], run["job_id"], run["id"])
                if current["cancel_requested"] or (folder / "cancel.request").exists():
                    raise ProviderFailure("RUN_CANCELLED")
                if stop_event.is_set():
                    return None
                current = self.progress(current, provider_updates={provider: {"status": "RUNNING"}})
                self.reserve(current, provider, piece)
                self.progress(
                    current,
                    provider_max_updates={provider: {"attempts": piece.index + 1}},
                    external_asr_calls_delta=1,
                    audio_processed=True,
                )
                dispatched = True
                raw, transcript = self.call(provider, audio_path.read_bytes())
                envelope = {
                    "mode": "live",
                    "audio_processed": True,
                    "source_sha256": run["source_sha256"],
                    "piece": piece.model_dump(),
                    "plan_sha256": plan_digest,
                    "raw": raw,
                    "transcript": offset_transcript(transcript, piece).model_dump(),
                }
                self.service.write_result(run, f"{provider}-chunk-{piece.index:04d}", envelope)
            finally:
                audio_path.unlink(missing_ok=True)

        transcript = ProviderTranscript.model_validate(envelope["transcript"])
        with completed_lock:
            completed_indices.add(piece.index)
            completed_count = len(completed_indices)
        self.progress(
            run,
            provider_max_updates={provider: {"completed_chunks": completed_count}},
        )
        return {
            "piece": piece,
            "envelope": envelope,
            "transcript": transcript,
            "dispatched": dispatched,
        }

    def process_provider_chunks(self, run, provider, pieces, plan_digest, job, storage_lock):
        folder = self.service.folder(run["job_id"], run["id"])
        final = folder / f"{provider}.json"
        if final.exists():
            data = final.read_bytes()
            envelope = json.loads(data)
            if (envelope.get("mode") != "live" or envelope.get("source_sha256") != run["source_sha256"]
                    or envelope.get("plan_sha256") != plan_digest or envelope.get("chunk_count") != len(pieces)):
                raise ProviderFailure("RESULT_PROVENANCE_INVALID", uncertain=True)
            return hashlib.sha256(data).hexdigest(), len(pieces), 0

        stop_event = threading.Event()
        completed_indices = set()
        completed_lock = threading.Lock()
        results = {}
        failure = None
        with ThreadPoolExecutor(max_workers=min(CHUNK_CONCURRENCY, len(pieces))) as executor:
            futures = {
                executor.submit(
                    self.process_provider_chunk,
                    run,
                    provider,
                    piece,
                    plan_digest,
                    job,
                    storage_lock,
                    stop_event,
                    completed_indices,
                    completed_lock,
                ): piece
                for piece in pieces
            }

            def stop_after_failure(future):
                if future.exception() is not None:
                    stop_event.set()

            for future in futures:
                future.add_done_callback(stop_after_failure)

            for future in as_completed(futures):
                piece = futures[future]
                try:
                    result = future.result()
                except (ProviderFailure, HTTPException) as error:
                    stop_event.set()
                    if isinstance(error, ProviderFailure):
                        log_provider_failure(provider, run["id"], piece.index, error)
                    if failure is None:
                        failure = error
                else:
                    if result is not None:
                        results[piece.index] = result

        if failure is not None:
            raise failure
        if len(results) != len(pieces):
            raise ProviderFailure("RUN_CANCELLED")

        chunks, segments, texts = [], [], []
        for piece in pieces:
            result = results[piece.index]
            envelope = result["envelope"]
            transcript = result["transcript"]
            chunks.append({"piece": piece.model_dump(), "response": envelope["raw"]})
            texts.append(transcript.text)
            segments.extend(transcript.segments)
        dispatched = sum(result["dispatched"] for result in results.values())

        combined = ProviderTranscript(
            provider=provider,
            model=MODELS[provider],
            mode="live",
            language="ko",
            text="\n".join(texts),
            segments=segments,
        )
        envelope = {
            "mode": "live",
            "audio_processed": True,
            "source_sha256": run["source_sha256"],
            "chunk_count": len(pieces),
            "plan_sha256": plan_digest,
            "segmentation_plan": run.get("segmentation_plan"),
            "raw": {"chunks": chunks},
            "transcript": combined.model_dump(),
        }
        digest = self.service.write_result(run, provider, envelope)
        return digest, len(pieces), dispatched

    def process_one_provider(self, run, provider, pieces, plan_digest, job, storage_lock):
        current = self.repo.get(run["project_id"], run["job_id"], run["id"])
        folder = self.service.folder(run["job_id"], run["id"])
        if current["cancel_requested"] or (folder / "cancel.request").exists():
            return
        try:
            digest, count, _ = self.process_provider_chunks(
                current, provider, pieces, plan_digest, job, storage_lock
            )
            current = self.repo.get(run["project_id"], run["job_id"], run["id"])
            next_state = {
                "status": "SUCCEEDED",
                "error_code": None,
                "result_run_id": run["id"],
                "result_sha256": digest,
                "completed_chunks": count,
            }
        except ProviderFailure as error:
            if error.code == "RUN_CANCELLED":
                return
            current = self.repo.get(run["project_id"], run["job_id"], run["id"])
            next_state = {
                "status": "UNKNOWN" if error.uncertain else "FAILED",
                "error_code": error.code,
            }
        self.progress(current, provider_updates={provider: next_state})

    def process_locked(self, marker, run):
        folder = self.service.folder(run["job_id"], run["id"])
        try:
            if not self.enabled():
                raise ProviderFailure("EXTERNAL_CALLS_DISABLED")
            self.owner_still_approved(run)
            self.validate_source(run)
            job = self.jobs.repo.get(run["project_id"], run["job_id"])
            plan = run.get("segmentation_plan")
            pieces = slices(plan, run["source_sha256"], math.ceil(job["audio"]["duration_seconds"] * 1000))
            run = self.progress(run, status="RUNNING", error_code=None)
            pending = [
                provider
                for provider in ACTIVE_PROVIDER_KEYS
                if run["providers"][provider]["status"] in {"PENDING", "RUNNING"}
            ]
            with ThreadPoolExecutor(max_workers=len(ACTIVE_PROVIDER_KEYS)) as executor:
                futures = [
                    executor.submit(
                        self.process_one_provider,
                        run,
                        provider,
                        pieces,
                        plan["sha256"],
                        job,
                        self.storage_lock,
                    )
                    for provider in pending
                ]
                for future in futures:
                    future.result()

            current = self.repo.get(run["project_id"], run["job_id"], run["id"])
            cancelled = current["cancel_requested"] or (folder / "cancel.request").exists()
            providers = {key: dict(value) for key, value in current["providers"].items()}
            legacy_openrouter = providers.get("openrouter")
            if legacy_openrouter and legacy_openrouter["status"] in {"PENDING", "RUNNING"}:
                # A pre-change queued run must not wake up an OpenRouter call
                # after restart. Preserve completed historical states; only an
                # unfinished legacy dispatch is explicitly skipped.
                providers["openrouter"] = {
                    **legacy_openrouter,
                    "status": "SKIPPED",
                    "error_code": "PROVIDER_DISABLED",
                }
            if cancelled:
                providers = {key: ({**value, "status": "CANCELLED"} if value["status"] in {"PENDING", "RUNNING"} else value)
                             for key, value in providers.items()}
                status = "CANCELLED"
            else:
                states = [providers[key]["status"] for key in ACTIVE_PROVIDER_KEYS]
                status = "SUCCEEDED" if all(value == "SUCCEEDED" for value in states) else "PARTIAL" if "SUCCEEDED" in states else "FAILED"
            self.progress(current, status=status, providers=providers, cancel_requested=cancelled, completed_at=now())
            marker.unlink(missing_ok=True)
        except ProviderFailure as error:
            current = self.repo.get(run["project_id"], run["job_id"], run["id"])
            providers = {key: ({**value, "status": "UNKNOWN" if error.uncertain else "FAILED", "error_code": error.code}
                               if value["status"] in {"PENDING", "RUNNING"} else value) for key, value in current["providers"].items()}
            self.progress(current, status="FAILED", providers=providers, error_code=error.code, completed_at=now())
            marker.unlink(missing_ok=True)
        except HTTPException as error:
            if error.status_code not in {403, 404, 422}:
                raise
            current = self.repo.get(run["project_id"], run["job_id"], run["id"])
            self.progress(current, status="FAILED", error_code="ACCESS_OR_AUDIO_INVALID", completed_at=now())
            marker.unlink(missing_ok=True)
