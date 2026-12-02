from typing import Annotated
from uuid import UUID
from pydantic import Field
from app.schemas.models import StrictModel


class SnapshotInput(StrictModel):
    request_id: UUID
    label: str = Field(default='', max_length=80)
    result_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    structure_revision: int = Field(ge=0, le=5000, strict=True)
    segment_revisions: dict[Annotated[str, Field(min_length=1, max_length=150, pattern=r'^[A-Za-z0-9:_-]+$')], Annotated[int, Field(ge=1, le=1000000, strict=True)]] = Field(min_length=1, max_length=5000)


class SnapshotCancel(StrictModel):
    expected_revision: int = Field(ge=1, strict=True)
