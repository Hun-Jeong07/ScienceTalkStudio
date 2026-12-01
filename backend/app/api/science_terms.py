from uuid import UUID
from typing import Literal
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from app.api.projects import approved_user
from app.schemas.models import User
from app.schemas.science_terms import CatalogPreview, CatalogImport, CatalogRestore, CatalogMatchInput
from app.security.permissions import require_admin
from app.services.science_terms import metadata, match_catalog

router = APIRouter(prefix="/api/v1", tags=["science-terms"])


def administrator(user: User = Depends(approved_user)):
    require_admin(user)
    return user


@router.get("/science-terms")
def current(request: Request, user: User = Depends(approved_user)):
    return request.app.state.science_catalog.current()


@router.post("/admin/science-terms/preview")
def preview(payload: CatalogPreview, request: Request, user: User = Depends(administrator)):
    return request.app.state.science_catalog.preview(payload, user)


@router.post("/admin/science-terms/import")
def commit(payload: CatalogImport, request: Request, user: User = Depends(administrator)):
    return request.app.state.science_catalog.commit(payload, user)


@router.post("/admin/science-terms/restore")
def restore(payload: CatalogRestore, request: Request, user: User = Depends(administrator)):
    return request.app.state.science_catalog.restore(payload, user)


@router.get("/admin/science-terms/history")
def history(request: Request, offset: int = Query(0, ge=0, le=200), limit: int = Query(10, ge=1, le=10), user: User = Depends(administrator)):
    items = request.app.state.science_catalog.repo.history(offset, limit+1)
    return {"items": [metadata(v) for v in items[:limit]], "next_offset": offset+limit if len(items)>limit else None}


@router.get("/admin/science-terms/versions/{version_id}")
def version_detail(version_id: UUID, request: Request, user: User = Depends(administrator)):
    version = request.app.state.science_catalog.repo.version(str(version_id))
    return {**metadata(version), "terms": version["terms"]}


@router.get("/admin/science-terms/export")
def export(request: Request, format: Literal["csv", "json"] = "json", version_id: UUID | None = None, user: User = Depends(administrator)):
    content, mime = request.app.state.science_catalog.export(format, str(version_id) if version_id else None)
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="science-terms.{format}"'})


@router.post("/projects/{project_id}/jobs/{job_id}/runs/{run_id}/transcript/science-terms")
def matches(project_id: str, job_id: UUID, run_id: UUID, payload: CatalogMatchInput, request: Request, user: User = Depends(approved_user)):
    return match_catalog(request.app.state.review, request.app.state.science_catalog, project_id, str(job_id), str(run_id), user, payload)
