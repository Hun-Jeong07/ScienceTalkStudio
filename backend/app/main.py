from typing import Literal

from fastapi import Depends, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from app.config import Settings
from app.repositories.local import LocalRepository
from app.schemas.models import Project, ProjectInput, SegmentEdit, User
from app.security.auth import current_user
from app.services.export import export_transcript


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    repo = LocalRepository(settings.local_data_dir)
    api = FastAPI(title="ScienceTalk Studio", version="0.1.0", description="Phase 1 · 로컬 Mock 개발 API. 외부 음성 전송 없음.")
    api.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                       allow_credentials=False, allow_methods=["GET", "POST", "PATCH"],
                       allow_headers=["Authorization", "Content-Type"])

    @api.middleware("http")
    async def no_sensitive_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @api.get("/health")
    def health():
        return {"status": "ok", "service": "sciencetalk-api", "mode": "mock", "version": "0.1.0"}

    @api.get("/api/v1/me", response_model=User)
    def me(user: User = Depends(current_user)):
        return user

    @api.get("/api/v1/system")
    def system(user: User = Depends(current_user)):
        return {"mode": "mock", "external_calls_enabled": False, "monthly_budget_krw": settings.monthly_budget_krw,
                "services": [{"name": name, "status": "not_connected"} for name in
                             ["Firebase Authentication", "Cloud Firestore", "Google Cloud Storage", "Cloud Tasks", "Cloudflare Whisper", "Google STT V2", "OpenRouter Qwen"]]}

    @api.get("/api/v1/projects")
    def projects(offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), user: User = Depends(current_user)):
        items = repo.list_projects(user.uid)
        return {"items": items[offset:offset+limit], "total": len(items), "mode": "mock"}

    @api.post("/api/v1/projects", response_model=Project, status_code=201)
    def create_project(payload: ProjectInput, user: User = Depends(current_user)):
        return repo.create_project(user.uid, payload)

    @api.get("/api/v1/projects/{project_id}", response_model=Project)
    def project(project_id: str, user: User = Depends(current_user)):
        return repo.get_project(user.uid, project_id)

    @api.get("/api/v1/transcripts/demo")
    async def transcript(user: User = Depends(current_user)):
        return await repo.transcript(user.uid)

    @api.patch("/api/v1/transcripts/demo/segments/{segment_id}")
    def edit(segment_id: str, payload: SegmentEdit, user: User = Depends(current_user)):
        return repo.edit(user.uid, segment_id, payload)

    @api.get("/api/v1/exports/demo")
    async def export(format: Literal["txt", "csv", "json"] = "txt", user: User = Depends(current_user)):
        content, mime = export_transcript(await repo.transcript(user.uid), format)
        return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="sciencetalk-mock.{format}"'})

    return api


app = create_app()
