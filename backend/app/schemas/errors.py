from pydantic import BaseModel


class ValidationIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorDetail(BaseModel):
    """Safe field errors or a service-level message, with no submitted values."""
    detail: str | list[ValidationIssue]
