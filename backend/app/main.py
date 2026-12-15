from typing import Literal
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from app.api.projects import approved_user, router as projects_router
from app.api.users import router as users_router
from app.api.jobs import router as jobs_router
from app.api.transcription import router as transcription_router
from app.api.clova_import import router as clova_import_router
from app.api.review import router as review_router
from app.api.validation import router as validation_router
from app.api.science_terms import router as science_terms_router
from app.config import Settings
from app.repositories.local import LocalRepository
from app.schemas.models import SegmentEdit, User
from app.schemas.errors import ErrorDetail
from app.services.export import export_transcript
from app.services.jobs import JobService
from app.services.transcription import TranscriptionService
from app.services.review import ReviewService
from app.services.science_terms import ScienceCatalog
from app.services.operations import OperationsService
from app.security.request_limits import RequestLimits
from app.api.operations import router as operations_router
from app.api.retention import router as retention_router
from app.services.retention import RetentionService
from app.services.snapshots import SnapshotService
from app.api.snapshots import router as snapshots_router
from app.api.study_timing import router as study_router
from app.services.study_timing import StudyTiming
from app.services.dashboard import DashboardService
from app.api.dashboard import router as dashboard_router
from app.api.access_audit import router as access_audit_router
from app.services.access_audit import AccessAudit
from app.services.research_evaluation import ResearchEvaluation
from app.api.research_evaluation import router as research_evaluation_router
from app.services.validation_pipeline import ValidationPipeline
from app.api.validation_pipeline import router as pipeline_router
from app.api.internal_tasks import router as internal_tasks_router
from starlette.concurrency import run_in_threadpool


class CORSFastAPI(FastAPI):
    def build_middleware_stack(self):
        app = super().build_middleware_stack()
        settings = self.state.settings
        return CORSMiddleware(
            app,
            allow_origins=settings.allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=[
                "Authorization", "Content-Type", "Range",
                "X-ScienceTalk-Workbook-SHA256", "X-ScienceTalk-Source-SHA256",
                "X-ScienceTalk-Same-Recording",
            ],
            expose_headers=[
                "Accept-Ranges",
                "Content-Length",
                "Content-Range",
                "Retry-After",
            ],
        )


def create_app(settings: Settings | None = None, repository=None, identity=None, storage=None, dispatcher=None, task_auth=None) -> FastAPI:
    settings = settings or Settings()
    samples = LocalRepository(settings.local_data_dir)
    if settings.auth_mode == "mock":
        repo = repository or samples
    else:
        from app.repositories.firestore import FirestoreRepository
        from app.services.firebase import FirebaseIdentity, firebase_app, firestore_client
        if repository is None or identity is None:
            sdk = firebase_app(settings)
            repo = repository or FirestoreRepository(firestore_client(sdk))
            identity = identity or FirebaseIdentity(sdk, settings.auth_mode)
        else:
            repo = repository

    if settings.task_backend == "cloud_tasks":
        from app.services.cloud_tasks import CloudTaskAuthenticator, CloudTaskDispatcher
        dispatcher = dispatcher or CloudTaskDispatcher(settings)
        task_auth = task_auth or CloudTaskAuthenticator(settings)
    jobs = JobService(repo, settings, storage=storage, dispatcher=dispatcher)
    transcription = TranscriptionService(jobs)

    @asynccontextmanager
    async def lifespan(api):
        jobs.start()
        transcription.start()
        api.state.access_audit.start()
        try:
            yield
        finally:
            api.state.access_audit.stop()
            transcription.stop()
            jobs.stop()

    api = CORSFastAPI(title="ScienceTalk Studio", version="0.41.0", description="인증·전사·편집·음성 재생 API", lifespan=lifespan,
                      responses={422:{'description':'입력 형식 오류 · 제출 값과 내부 오류는 반환하지 않음','model':ErrorDetail}})
    api.state.settings = settings
    api.state.repo = repo
    api.state.identity = identity
    api.state.jobs = jobs
    api.state.transcription = transcription
    api.state.task_auth = task_auth
    api.state.review = ReviewService(transcription)
    api.state.science_catalog = ScienceCatalog(repo)
    api.state.operations = OperationsService(repo, jobs)
    api.state.retention = RetentionService(repo, jobs, api.state.operations)
    api.state.snapshots = SnapshotService(api.state.review, api.state.operations)
    api.state.study = StudyTiming(repo, jobs, api.state.operations)
    api.state.dashboard = DashboardService(api.state.review, api.state.operations)
    api.state.access_audit = AccessAudit(settings, api.state.operations)
    api.state.evaluation = ResearchEvaluation(api.state.review,api.state.operations,api.state.study)
    api.state.pipeline = ValidationPipeline(api.state.review, api.state.science_catalog, api.state.operations, api.state.study)
    api.state.evaluation.pipeline = api.state.pipeline
    transcription.live.operations = api.state.operations
    api.state.request_limits = RequestLimits(api.state.operations)

    @api.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        # Uploaded text and credentials must not be echoed in validation errors.
        details = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
        return JSONResponse({"detail": details}, status_code=422)

    api.include_router(projects_router)
    api.include_router(users_router)
    api.include_router(jobs_router)
    api.include_router(transcription_router)
    api.include_router(clova_import_router)
    api.include_router(review_router)
    # Comparison and the evidence pipeline are part of the authenticated
    # review workflow, including Firebase production mode.  They do not
    # expose storage or provider credentials and keep the same project
    # ownership checks as the transcript editor.  Keeping them outside the
    # research/admin-only block avoids a production 404 when the editor asks
    # for comparison or validation evidence.
    api.include_router(validation_router)
    api.include_router(pipeline_router)
    if settings.app_env != "production":
        # Research/development panels stay available for regression work, not the focused service.
        api.include_router(science_terms_router)
        api.include_router(operations_router)
        api.include_router(retention_router)
        api.include_router(snapshots_router)
        api.include_router(study_router)
        api.include_router(dashboard_router)
        api.include_router(access_audit_router)
        api.include_router(research_evaluation_router)
    if settings.task_backend == "cloud_tasks":
        api.include_router(internal_tasks_router)

    @api.middleware("http")
    async def no_sensitive_cache(request, call_next):
        audit_id = None
        try:
            api.state.request_limits.before_auth(request)
            if api.state.access_audit.enabled:
                audit_id = await run_in_threadpool(api.state.access_audit.reserve, request)
            request.state.audit_id = audit_id
            response = await call_next(request)
        except HTTPException as error:
            response = JSONResponse({'detail': error.detail}, status_code=error.status_code, headers=error.headers)
        except BaseException:
            if audit_id is not None:
                await run_in_threadpool(api.state.access_audit.finish, audit_id, request, 500)
            raise
        if audit_id is not None:
            await run_in_threadpool(api.state.access_audit.finish, audit_id, request, response.status_code)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @api.get("/health")
    def health():
        return {"status": "ok", "service": "sciencetalk-api", "mode": settings.asr_mode, "auth_mode": settings.auth_mode, "version": "0.41.0"}

    @api.get("/api/v1/system")
    def system(user: User = Depends(approved_user)):
        status = "mock" if settings.auth_mode == "mock" else "emulator" if settings.auth_mode == "emulator" else "connected"
        actual = settings.asr_mode in {"cloudflare", "multi"}
        multi = settings.asr_mode == "multi"
        return {"mode": settings.asr_mode, "auth_mode": settings.auth_mode, "external_calls_enabled": actual, "monthly_budget_krw": api.state.operations.cached_limits()['monthly_budget_krw'],
                "services": [{"name": "Firebase Authentication", "status": status}, {"name": "Cloud Firestore", "status": status}, {"name": "비공개 GCS" if settings.storage_backend == "gcs" else "서버 음성 저장소", "status": "connected"},
                             {"name": "Cloud Tasks", "status": "configured" if settings.task_backend == "cloud_tasks" else "not_connected"},
                             {"name": "Cloudflare Whisper", "status": "configured" if actual else "not_connected"},
                             {"name": "Google STT V2", "status": "configured" if multi else "not_connected"},
                             {"name": "OpenRouter Qwen", "status": "disabled_new_runs" if multi else "legacy_only"}]}

    if settings.app_env != "production":
        @api.post("/api/v1/jobs", status_code=501)
        def start_job(user: User = Depends(approved_user)):
            raise HTTPException(501, "음성 전사는 아직 연결되지 않았습니다.")

        @api.get("/api/v1/transcripts/demo")
        async def transcript(user: User = Depends(approved_user)):
            return await samples.transcript(user.uid)

        @api.patch("/api/v1/transcripts/demo/segments/{segment_id}")
        def edit(segment_id: str, payload: SegmentEdit, user: User = Depends(approved_user)):
            return samples.edit(user.uid, segment_id, payload)

        @api.get("/api/v1/exports/demo")
        async def export(format: Literal["txt", "csv", "json"] = "txt", user: User = Depends(approved_user)):
            content, mime = export_transcript(await samples.transcript(user.uid), format)
            return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="sciencetalk-mock.{format}"'})

    if settings.auth_mode != "mock":
        from google.api_core.exceptions import GoogleAPICallError

        @api.exception_handler(GoogleAPICallError)
        async def storage_unavailable(request, error):
            return JSONResponse({"detail": "저장소에 연결할 수 없습니다. 잠시 후 다시 시도하세요."}, status_code=503)

    return api


app = create_app()
