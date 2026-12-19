"""The lean public Run read: verdict, findings, billing and the optional standards and learning parts."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, field_validator

from zenture._contract.response_base import RunResponseModel, coerce_tuple

FindingRef = Annotated[str, Field(max_length=256, pattern=r"^finding:[A-Za-z0-9_./:-]{1,247}$")]

FindingCategory = Literal[
    "contradicted",
    "unsupported",
    "unverifiable",
    "calculation",
    "requirement",
    "constraint",
    "standard",
    "source_inconsistent",
]


class RunStatus(StrEnum):
    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_DEPENDENCY = "waiting_for_dependency"
    PARTIALLY_COMPLETE = "partially_complete"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    CANCEL_REQUESTED = "cancel_requested"
    SUCCEEDED = "succeeded"
    BUDGET_EXHAUSTED = "budget_exhausted"


class PublicDecision(StrEnum):
    READY = "ready"
    REVISE = "revise"
    HUMAN_REVIEW = "human_review"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class PublicRunEvidence(RunResponseModel):
    """A web source (url and excerpt) or untrusted file text (excerpt only, flagged)."""

    url: str | None = Field(
        default=None, max_length=512, pattern="^https?://[^\\x00-\\x20\\x7f<>\"']+$"
    )
    excerpt: str | None = Field(default=None, min_length=1, max_length=200)
    untrusted_file_text: Literal[True] | None = None


class PublicRunFinding(RunResponseModel):
    ref: str = Field(max_length=256, pattern=r"^finding:[A-Za-z0-9_./:-]{1,247}$")
    proven: bool
    problem: str = Field(min_length=1, max_length=1000)
    category: FindingCategory | None = None
    location: str | None = Field(default=None, min_length=1, max_length=256)
    evidence: PublicRunEvidence | None = None
    fix: str | None = Field(default=None, min_length=1, max_length=512)


class PublicRunBilling(RunResponseModel):
    """Final Credits of the Run; `pending` while settlement follows (no amount yet)."""

    status: Literal["pending", "settled", "released", "unavailable"]
    amount: str | None = Field(default=None, pattern=r"^(0|[1-9][0-9]{0,11})\.[0-9]{2}$")
    unit: Literal["credits"] = "credits"


class PublicRunStandard(RunResponseModel):
    """A standard pinned to the Run: id and result, never the standard's text."""

    standard_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    result: Literal["met", "violated", "unverifiable", "n/a"]


class PublicRunLearning(RunResponseModel):
    essence: str = Field(min_length=1, max_length=600)


class PublicRunLimitation(RunResponseModel):
    """What the Run did not check or could not cover, as the Engine stated it."""

    limitation_ref: str = Field(max_length=256, pattern=r"^limitation:[A-Za-z0-9_./:-]{1,244}$")
    summary: str = Field(min_length=1, max_length=512)


GuidanceSeverity = Literal["blocking", "major", "minor"]


class PublicSpan(RunResponseModel):
    """A marked passage (full view): code-point offsets in the named input; a withheld one names only its origin."""

    origin: Literal["answer", "task", "reference_file"]
    anchor: str | None = Field(default=None, max_length=64)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)
    withheld: Literal[True] | None = None


class PublicEvidenceRef(RunResponseModel):
    """What a finding rests on (full view): kind and provenance of the place, never a quote."""

    kind: Literal["input_anchor", "requirement", "standard", "source_occurrence", "operand"]
    ref: str = Field(max_length=64)
    provenance: Literal["answer", "task", "reference_file", "web_source"]


class _GuidanceItem(RunResponseModel):
    spans: tuple[PublicSpan, ...] | None = Field(default=None, max_length=3)
    evidence_refs: tuple[PublicEvidenceRef, ...] | None = Field(default=None, max_length=8)

    @field_validator("spans", "evidence_refs", mode="before")
    @classmethod
    def _items(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicGuidanceFinding(_GuidanceItem):
    ref: str = Field(max_length=64, pattern=r"^finding:[A-Za-z0-9._-]{1,64}$")
    category: FindingCategory
    severity: GuidanceSeverity
    proven: bool
    action: Literal[
        "edit_text",
        "align_with_source",
        "recalculate",
        "fulfil_requirement",
        "reconcile_statements",
        "repair_citation",
        "supply_evidence",
        "request_human_decision",
        "check_scope",
    ]
    location: str = Field(min_length=1, max_length=256)
    problem: str = Field(min_length=1, max_length=512)
    evidence: str = Field(min_length=1, max_length=1000)
    fix: str = Field(min_length=1, max_length=512)


class PublicGuidanceQuestion(_GuidanceItem):
    ref: str = Field(max_length=64, pattern=r"^open_point:[A-Za-z0-9._-]{1,64}$")
    question: str = Field(min_length=1, max_length=512)
    why: str = Field(min_length=1, max_length=512)


class PublicGuidanceLimitation(_GuidanceItem):
    ref: str = Field(max_length=64, pattern=r"^limitation:[A-Za-z0-9._-]{1,64}$")
    summary: str = Field(min_length=1, max_length=512)
    instruction: str = Field(min_length=1, max_length=512)
    severity: GuidanceSeverity | None = None


class PublicChangeItem(RunResponseModel):
    ref: str = Field(max_length=64)
    label: str | None = Field(default=None, min_length=1, max_length=200)


class PublicGuidanceChanges(RunResponseModel):
    """A revision Run only: how the findings of the Run it revises changed."""

    status: Literal["complete", "partial", "unavailable"]
    resolved: tuple[PublicChangeItem, ...] = Field(max_length=128)
    open: tuple[PublicChangeItem, ...] = Field(max_length=128)
    new: tuple[PublicChangeItem, ...] = Field(max_length=128)

    @field_validator("resolved", "open", "new", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicCitationCoverage(RunResponseModel):
    """How far the cited web sources were checked; open obligations by closed reason."""

    occurrences_total: int = Field(ge=0, le=100_000)
    occurrences_open: int = Field(ge=0, le=100_000)
    obligations_total: int = Field(ge=0, le=100_000)
    obligations_closed: int = Field(ge=0, le=100_000)
    obligations_open_by_reason: dict[str, int]
    groups: tuple[dict[str, object], ...] = Field(max_length=64)

    @field_validator("groups", mode="before")
    @classmethod
    def _groups(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicLegalNotice(RunResponseModel):
    """The owner has not accepted the current terms; the Run is never blocked by it."""

    code: Literal["legal_acceptance_pending"] = "legal_acceptance_pending"
    accept_url: str = Field(
        min_length=1, max_length=512, pattern="^https?://[^\\x00-\\x20\\x7f<>\"']+$"
    )
    terms_version: str = Field(min_length=1, max_length=64)
    privacy_version: str = Field(min_length=1, max_length=64)


class PublicSafeResultCitationCoverage(RunResponseModel):
    """Present only when the Run checked cited web sources."""

    citations: PublicCitationCoverage


class PublicRunResolvedFinding(RunResponseModel):
    """A finding of the revised Run that no longer stands: its category and the quoted place it sat at."""

    category: FindingCategory | None = None
    location: str | None = Field(default=None, min_length=1, max_length=256)


class PublicRunChanges(RunResponseModel):
    """What a revision Run changed about the findings of the Run it revises; all three lists are always stated."""

    resolved: tuple[PublicRunResolvedFinding, ...] = Field(max_length=128)
    open: tuple[FindingRef, ...] = Field(max_length=128)
    new: tuple[FindingRef, ...] = Field(max_length=128)

    @field_validator("resolved", "open", "new", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicRunResponse(RunResponseModel):
    """Summary of a Run: terminal runs carry the verdict, non-terminal ones `next_action` and a hint."""

    run_id: str = Field(pattern=r"^run_[A-Za-z0-9_-]{3,128}$")
    status: RunStatus
    acceptance_decision: PublicDecision | None = None
    reason: str | None = Field(default=None, max_length=128)
    next_action: str | None = Field(default=None, max_length=256)
    hint: str | None = Field(default=None, min_length=1, max_length=1000)
    findings: (
        Annotated[tuple[PublicGuidanceFinding, ...], Field(max_length=128)]
        | Annotated[tuple[PublicRunFinding, ...], Field(max_length=128)]
        | None
    ) = Field(default=None, union_mode="left_to_right")
    billing: PublicRunBilling | None = None
    limitations: (
        Annotated[tuple[PublicGuidanceLimitation, ...], Field(max_length=64)]
        | Annotated[tuple[PublicRunLimitation, ...], Field(max_length=64)]
    ) = Field(default=(), union_mode="left_to_right")
    standards: tuple[PublicRunStandard, ...] | None = Field(default=None, max_length=16)
    learning: PublicRunLearning | None = None
    eta_seconds: int | None = Field(default=None, ge=0, le=86_400)
    changes: PublicGuidanceChanges | PublicRunChanges | None = Field(
        default=None, union_mode="left_to_right"
    )
    questions: tuple[PublicGuidanceQuestion, ...] | None = Field(default=None, max_length=32)
    message: str | None = Field(
        default=None, min_length=1, max_length=600, pattern=r"^[^\x00-\x1f<>]+$"
    )
    coverage: PublicSafeResultCitationCoverage | None = None
    legal_notice: PublicLegalNotice | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, value: object) -> object:
        return RunStatus(value) if isinstance(value, str) else value

    @field_validator("acceptance_decision", mode="before")
    @classmethod
    def _acceptance_decision(cls, value: object) -> object:
        return PublicDecision(value) if isinstance(value, str) else value

    @field_validator("findings", "limitations", "standards", "questions", mode="before")
    @classmethod
    def _collections(cls, value: object) -> object:
        return coerce_tuple(value)
