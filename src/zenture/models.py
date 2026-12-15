"""Shared Pydantic models for client-internal public API data."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from zenture.validation_issues import ValidationConstraints as ValidationConstraints
from zenture.validation_issues import ValidationIssue as ValidationIssue
from zenture.validation_issues import safe_issues


class SDKBaseModel(BaseModel):
    """Strict, immutable base model for client value objects."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ForwardCompatibleError(SDKBaseModel):
    """Forward-compatible public API error object."""

    code: str
    message: str
    issues: tuple[ValidationIssue, ...] = ()
    retryable: bool = False
    retry_after_seconds: int | None = Field(default=None, ge=1, le=3600)
    reason: str | None = Field(default=None, max_length=128)
    next_action: str | None = Field(default=None, max_length=256)

    @field_validator("issues", mode="before")
    @classmethod
    def _issues(cls, value: object) -> tuple[ValidationIssue, ...]:
        return safe_issues(value)


class ForwardCompatibleErrorEnvelope(SDKBaseModel):
    """Forward-compatible public API error envelope.

    This intentionally accepts unknown future error codes so the client can preserve
    them as `ZentureAPIError` instead of treating a valid future response as a
    contract mismatch.
    """

    error: ForwardCompatibleError
    request_id: str | None = None


class RateLimitInfo(SDKBaseModel):
    """Parsed rate-limit and retry metadata."""

    limit: int | None = None
    remaining: int | None = None
    reset_after: float | None = None
    retry_after: float | None = None
