from typing import Annotated
from uuid import UUID
from urllib.parse import urlsplit
from pydantic import Field, field_validator
from app.schemas.models import StrictModel


class CatalogSource(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    url: str = Field(default="", max_length=2000)
    version: str = Field(min_length=1, max_length=100)
    usagePermission: str = Field(min_length=1, max_length=1000)
    rightsConfirmed: bool = Field(strict=True)

    @field_validator("title", "version", "usagePermission")
    @classmethod
    def required_text(cls, value):
        if not value.strip(): raise ValueError("출처·버전·사용 권한을 입력하세요.")
        return value.strip()

    @field_validator("url")
    @classmethod
    def source_url(cls, value):
        if value and (urlsplit(value).scheme not in {"https", "http"} or not urlsplit(value).netloc or urlsplit(value).username is not None):
            raise ValueError("출처 URL은 http/https 형식이어야 합니다.")
        return value

    @field_validator("rightsConfirmed")
    @classmethod
    def confirmed(cls, value):
        if value is not True: raise ValueError("자료 사용 권한을 확인하세요.")
        return value


class ScienceTerm(StrictModel):
    term: str = Field(min_length=1, max_length=80)
    normalizedTerm: str = Field(default="", max_length=80)
    subjectArea: str = Field(default="", max_length=80)
    schoolLevel: str = Field(default="", max_length=80)
    grade: str = Field(default="", max_length=80)
    curriculumCode: str = Field(default="", max_length=100)
    relatedTerms: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list, max_length=20)
    source: str = Field(default="", max_length=300)
    version: str = Field(default="", max_length=100)

    @field_validator("term")
    @classmethod
    def clean_term(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value): raise ValueError("용어 표기를 확인하세요.")
        return value


class CatalogPreview(StrictModel):
    file_name: str = Field(min_length=1, max_length=120, pattern=r"(?i)^[^/\\:\x00-\x1f]+\.(csv|json)$")
    file_text: str = Field(min_length=1, max_length=524288)
    source: CatalogSource


class CatalogImport(CatalogPreview):
    request_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    preview_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    preview_token: str = Field(pattern=r"^[a-f0-9]{64}$")


class CatalogRestore(StrictModel):
    request_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    version_id: UUID


class CatalogMatchInput(StrictModel):
    query: str = Field(default="", max_length=80)
    offset: int = Field(default=0, ge=0, le=500000, strict=True)
    limit: int = Field(default=20, ge=1, le=50, strict=True)
