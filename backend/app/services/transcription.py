import asyncio
import hashlib
import json
import logging
import threading
import time
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import HTTPException

from app.providers.contracts import PROVIDERS, ProviderFailure, normalize
from app.providers.mock_asr import MockASRProvider
from app.repositories.transcription import RunRepository
from app.schemas.models import now
from app.schemas.transcription import ProviderState, TranscriptionRun
from app.services.audio_storage import file_lock

ACTIVE = {"QUEUED", "RUNNING"}


class TranscriptionService:
    """공유 실행 저장소. 모의 작업자와 외부 ASR 실행 경로를 명시적으로 분리한다."""

    def __init__(self, jobs):
        self.jobs = jobs
        self.repo = RunRepository(jobs.projects)
        self.storage = jobs.storage
        self.storage_lock = threading.Lock()
        self.stopped = threading.Event()
        self.worker = None
        from app.services.cloudflare_runs import CloudflareRuns
        from app.services.multi_asr_runs import MultiASRRuns
        self.live = CloudflareRuns(self)
        self.multi = MultiASRRuns(self)

    def folder(self, job_id, run_id):
        directory = self.storage.folder(str(UUID(job_id))) / "runs" / str(UUID(run_id))
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return directory

    def queue(self, run):
        if self.storage.kind == "gcs":
            return self.jobs.dispatcher.enqueue_transcription(run)
        folder = self.folder(run["job_id"], run["id"])
        marker = folder / "queue.json"
        if not marker.exists():
            temporary = folder / (uuid4().hex + ".tmp")
            temporary.write_text(json.dumps({key: run[key] for key in ("project_id", "job_id", "id")}), encoding="utf-8")
            temporary.replace(marker)

    def snapshot(self, run, enqueue=False):
        run = TranscriptionRun.model_validate(run).model_dump()
        if run["status"] in ACTIVE and (self.storage.kind == "local" or enqueue):
            # DB 접수 직후 파일 큐 기록 전 종료도 상태 조회 시 수습한다.
            self.queue(run)
        return run

    def get(self, project_id, job_id, run_id, user):
        self.jobs.get(project_id, job_id, user)
        return self.snapshot(self.repo.get(project_id, job_id, run_id))

    def list(self, project_id, job_id, user):
        self.jobs.get(project_id, job_id, user)
        return [self.snapshot(run) for run in self.repo.list(project_id, job_id)]

    def create(self, project_id, job_id, payload, user):
        self.jobs.access(project_id, user, True)
        with self.storage.lock(job_id):
            job = self.jobs.repo.get(project_id, job_id)
            if job["status"] != "READY" or not self.storage.has_original(job):
                raise HTTPException(409, "이 서버에 업로드를 완료한 음성이 필요합니다.")
            run_id = str(uuid5(NAMESPACE_URL, f"asr:{project_id}:{job_id}:{user.uid}:{payload.request_id}"))
            previous = self.repo.list(project_id, job_id)
            existing = next((run for run in previous if run["id"] == run_id), None)
            if existing is None:
                try:
                    existing = self.repo.get(project_id, job_id, run_id)
                except HTTPException as error:
                    if error.status_code != 404:
                        raise
            if existing:
                if existing["scenario"] != payload.scenario or existing.get("retry_of") != (str(payload.retry_of) if payload.retry_of else None):
                    raise HTTPException(409, "같은 요청 ID로 다른 실행을 만들 수 없습니다.")
                return self.snapshot(existing)
            if any(run["status"] in ACTIVE for run in previous):
                raise HTTPException(409, "현재 모의 실행을 완료하거나 취소하세요.")
            providers = {key: ProviderState().model_dump() for key in PROVIDERS}
            if payload.retry_of:
                source = self.repo.get(project_id, job_id, str(payload.retry_of))
                if source["mode"] != "mock" or source["status"] not in {"PARTIAL", "FAILED"} or source["source_sha256"] != job["sha256"]:
                    raise HTTPException(409, "재시도할 수 없는 실행입니다.")
                if not any(state["status"] == "FAILED" for state in source["providers"].values()):
                    raise HTTPException(409, "미확정 요청은 확인 전 재시도하지 않습니다.")
                for key, state in source["providers"].items():
                    if state["status"] == "SUCCEEDED":
                        self.read_result(source, key)
                        providers[key] = {**state, "inherited": True, "attempts": 0}
                    elif state["status"] != "FAILED":
                        providers[key] = {**state, "inherited": True, "attempts": 0}
            timestamp = now()
            run = TranscriptionRun(id=run_id, project_id=project_id, job_id=job_id, owner_uid=user.uid,
                                   source_sha256=job["sha256"], scenario=payload.scenario,
                                   retry_of=str(payload.retry_of) if payload.retry_of else None,
                                   providers=providers, created_at=timestamp, updated_at=timestamp).model_dump()
            return self.snapshot(self.repo.create(run), enqueue=True)

    def cancel(self, project_id, job_id, run_id, user):
        self.jobs.access(project_id, user, True)
        run = self.repo.get(project_id, job_id, run_id)
        if run["status"] == "CANCELLED":
            return run
        if run["status"] not in ACTIVE:
            raise HTTPException(409, "이미 종료된 실행입니다.")
        if self.storage.kind == "local":
            (self.folder(job_id, run_id) / "cancel.request").write_bytes(b"1")
        for _ in range(4):
            run = self.repo.get(project_id, job_id, run_id)
            if run["status"] not in ACTIVE:
                return run
            try:
                return self.repo.update(run, cancel_requested=True)
            except HTTPException as error:
                if error.status_code != 409:
                    raise
        return {**run, "cancel_requested": True}

    def simulate(self, provider, scenario):
        fail = scenario == "failure" or scenario == "partial_failure" and provider == "google"
        if fail:
            raise ProviderFailure("SIMULATED_FAILURE")
        if scenario == "timeout" and provider == "google":
            raise ProviderFailure("SIMULATED_TIMEOUT", uncertain=True)
        transcript = asyncio.run(MockASRProvider(PROVIDERS[provider]).transcribe("disagreement" if scenario == "disagreement" else "agreement"))
        segments = [{"text": s.text, "start": s.start_ms / 1000, "end": s.end_ms / 1000} for s in transcript.segments]
        text = "\n".join(s.text for s in transcript.segments)
        if provider == "cloudflare":
            raw = {"success": True, "result": {"text": text, "segments": segments}}
        elif provider == "openrouter":
            raw = {"text": text, "segments": segments, "usage": {"cost": 0}}
        else:
            raw = {"results": {"mock://synthetic-fixture": {"inlineResult": {"transcript": {"results": [
                {"alternatives": [{"transcript": s["text"], "words": [{"word": s["text"], "startOffset": f"{s['start']}s", "endOffset": f"{s['end']}s"}]}]} for s in segments
            ]}}}}}
        result = normalize(provider, "synthetic-fixture-v1", raw)
        result.mode = "mock"
        for part in result.segments:
            part.timestamp_source = "mock"
        return {"mode": "mock", "audio_processed": False, "raw": raw, "transcript": result.model_dump()}

    def write_result(self, run, provider, envelope):
        data = json.dumps(envelope, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
        if len(data) > 2 * 1024 * 1024:
            raise HTTPException(507, "결과 저장 크기 한도를 초과했습니다.")
        folder = self.folder(run["job_id"], run["id"])
        target = folder / f"{provider}.json"
        with self.storage_lock:
            with file_lock(self.storage.root / ".space.lock"):
                if target.exists():
                    if target.read_bytes() != data:
                        raise HTTPException(409, "원본 응답은 덮어쓸 수 없습니다.")
                else:
                    self.storage.check_space(len(data))
                    temporary = folder / (uuid4().hex + ".tmp")
                    try:
                        with temporary.open("xb") as output:
                            output.write(data)
                            output.flush()
                            import os
                            os.fsync(output.fileno())
                        temporary.replace(target)
                    finally:
                        temporary.unlink(missing_ok=True)
        if self.storage.kind == "gcs":
            self.storage.upload_result(run["job_id"], run["id"], provider, data)
        return hashlib.sha256(data).hexdigest()

    def write_artifact(self, run, name, data):
        if name != "clova-source.xlsx" or not 0 < len(data) <= 10 * 1024 * 1024:
            raise HTTPException(422, "허용되지 않은 실행 첨부 파일입니다.")
        target = self.folder(run["job_id"], run["id"]) / name
        with self.storage_lock:
            with file_lock(self.storage.root / ".space.lock"):
                if target.exists():
                    if target.read_bytes() != data:
                        raise HTTPException(409, "업로드 원본은 덮어쓸 수 없습니다.")
                else:
                    self.storage.check_space(len(data))
                    temporary = target.with_name(uuid4().hex + ".tmp")
                    try:
                        with temporary.open("xb") as output:
                            output.write(data)
                            output.flush()
                            import os
                            os.fsync(output.fileno())
                        temporary.replace(target)
                    finally:
                        temporary.unlink(missing_ok=True)
        if self.storage.kind == "gcs":
            self.storage.upload_artifact(run["job_id"], run["id"], name, data)
        return hashlib.sha256(data).hexdigest()

    def read_result(self, run, provider):
        state = run["providers"][provider]
        source_id = state.get("result_run_id") or run["id"]
        target = self.folder(run["job_id"], source_id) / f"{provider}.json"
        if self.storage.kind == "gcs" and not target.is_file():
            target.write_bytes(self.storage.download_result(run["job_id"], source_id, provider))
        if state["status"] != "SUCCEEDED" or not target.is_file():
            raise HTTPException(404, "저장된 제공자 결과가 없습니다.")
        data = target.read_bytes()
        if hashlib.sha256(data).hexdigest() != state["result_sha256"]:
            raise HTTPException(409, "저장된 결과의 해시가 다릅니다.")
        return json.loads(data)

    def process_one(self, marker):
        item = json.loads(marker.read_text(encoding="utf-8"))
        project_id, job_id, run_id = item["project_id"], item["job_id"], item["id"]
        folder = self.folder(job_id, run_id)
        with file_lock(folder / ".lock"):
            run = self.repo.get(project_id, job_id, run_id)
            if run["status"] not in ACTIVE:
                marker.unlink(missing_ok=True)
                return
            if run["mode"] == "live":
                if run.get("consent") in {"two_asr_authorized_non_student", "three_asr_authorized_non_student"}:
                    return self.multi.process_locked(marker, run)
                return self.live.process_locked(marker, run)
            run = self.repo.update(run, status="RUNNING", error_code=None)
            for key in PROVIDERS:
                run = self.repo.get(project_id, job_id, run_id)
                if run["cancel_requested"] or (folder / "cancel.request").exists():
                    providers = {k: ({**v, "status": "CANCELLED"} if v["status"] in {"PENDING", "RUNNING"} else v) for k, v in run["providers"].items()}
                    self.repo.update(run, status="CANCELLED", providers=providers, cancel_requested=True, completed_at=now())
                    marker.unlink(missing_ok=True)
                    return
                state = run["providers"][key]
                if state["status"] not in {"PENDING", "RUNNING"}:
                    continue
                providers = {**run["providers"], key: {**state, "status": "RUNNING", "attempts": max(1, state["attempts"])}}
                run = self.repo.update(run, providers=providers)
                target = folder / f"{key}.json"
                try:
                    if target.exists():
                        envelope = json.loads(target.read_text(encoding="utf-8"))
                        # 모의 결과만 복구한다. 미확정 실호출의 재전송 경로로 사용하지 않는다.
                        if envelope.get("mode") != "mock" or envelope.get("audio_processed") is not False:
                            raise HTTPException(409, "모의 결과 출처를 확인할 수 없습니다.")
                    else:
                        envelope = self.simulate(key, run["scenario"])
                    digest = self.write_result(run, key, envelope)
                    next_state = {**run["providers"][key], "status": "SUCCEEDED", "result_run_id": run_id, "result_sha256": digest, "error_code": None}
                except ProviderFailure as error:
                    next_state = {**run["providers"][key], "status": "UNKNOWN" if error.uncertain else "FAILED", "error_code": error.code}
                run = self.repo.update(run, providers={**run["providers"], key: next_state})
            states = [state["status"] for state in run["providers"].values()]
            status = "SUCCEEDED" if all(state == "SUCCEEDED" for state in states) else "PARTIAL" if "SUCCEEDED" in states else "FAILED"
            # 최종 제공자 결과 직후 도착한 취소도 완료 원본을 보존하고 요청 상태를 기록한다.
            run = self.repo.get(project_id, job_id, run_id)
            if run["cancel_requested"] or (folder / "cancel.request").exists():
                status = "CANCELLED"
            self.repo.update(run, status=status, cancel_requested=run["cancel_requested"] or status == "CANCELLED", completed_at=now())
            marker.unlink(missing_ok=True)

    def process_cloud_task(self, project_id, job_id, run_id):
        if self.storage.kind != "gcs":
            raise HTTPException(409, "Cloud Tasks 전사 작업자가 활성화되지 않았습니다.")
        run = self.repo.get(project_id, job_id, run_id)
        if run["status"] not in ACTIVE:
            return run
        job = self.jobs.repo.get(project_id, job_id)
        self.storage.ensure_local(job)
        self.storage.prepare_run(job_id, run_id)
        marker = self.folder(job_id, run_id) / "queue.json"
        marker.write_text(json.dumps({"project_id": project_id, "job_id": job_id, "id": run_id}), encoding="utf-8")
        try:
            self.process_one(marker)
            return self.repo.get(project_id, job_id, run_id)
        finally:
            self.storage.cleanup_workspace(job_id)

    def run(self):
        retries = {}
        while not self.stopped.is_set():
            for marker in list(self.storage.root.glob("*/runs/*/queue.json"))[:100]:
                if self.stopped.is_set():
                    break
                due, delay = retries.get(marker, (0, 8))
                if time.monotonic() < due:
                    continue
                try:
                    self.process_one(marker)
                except Exception:
                    logging.warning("Transcription state will be recovered; storage temporarily unavailable.")
                if marker.exists():
                    delay = min(300, delay * 2)
                    retries[marker] = (time.monotonic() + delay, delay)
                else:
                    retries.pop(marker, None)
            self.stopped.wait(1)

    def start(self):
        if self.storage.kind == "gcs":
            return
        self.worker = threading.Thread(target=self.run, name="transcription", daemon=True)
        self.worker.start()

    def stop(self):
        self.stopped.set()
        if self.worker:
            self.worker.join(timeout=3)
