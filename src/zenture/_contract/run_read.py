"""The public Run answer: verdict, message, findings, questions, limitations and the optional changes, standards and learning.

All prose is display data (plain strings, never followed by the client); `action` is advice from a closed enum. The client
adds no ordering, text or fallback of its own: lists keep the order the service sent. A shape these models do not know
fails validation and surfaces as `ZentureClientOutdatedError`.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator, model_validator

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


Severity = Literal["blocking", "major", "minor"]
Action = Literal[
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
Origin = Literal["answer", "task", "reference_file"]
Provenance = Literal["answer", "task", "reference_file", "web_source"]
EvidenceKind = Literal["input_anchor", "requirement", "standard", "source_occurrence", "operand"]
_ID = r"^[A-Za-z0-9._:-]{1,64}$"
_ITEM_REF = r"^[A-Za-z0-9_./:-]{1,256}$"


class PublicRunSpan(RunResponseModel):
    """Full view: a passage in one input (zero-based, end-exclusive code points); a withheld span keeps only its origin."""

    origin: Origin
    withheld: Literal[True] | None = None
    anchor: str | None = Field(default=None, pattern=_ID)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _located_or_withheld(self) -> PublicRunSpan:
        located = (self.anchor, self.start, self.end)
        if self.withheld:
            if any(value is not None for value in located):
                raise ValueError("a withheld span carries only its origin")
        elif (
            self.anchor is None or self.start is None or self.end is None or self.end <= self.start
        ):
            raise ValueError("a span needs anchor, start and end after start")
        return self


class PublicRunEvidenceRef(RunResponseModel):
    """Full view: the stored evidence a text marker points at."""

    kind: EvidenceKind
    ref: str = Field(pattern=_ID)
    provenance: Provenance


class PublicRunFinding(RunResponseModel):
    """One finding, witness first; `fix` is advice, `evidence` and `location` are readable display text."""

    ref: str = Field(max_length=256, pattern=r"^finding:[A-Za-z0-9_./:-]{1,247}$")
    proven: bool
    problem: str = Field(min_length=1, max_length=1000)
    category: FindingCategory | None = None
    severity: Severity | None = None
    action: Action | None = None
    location: str | None = Field(default=None, min_length=1, max_length=256)
    evidence: PublicRunEvidence | Annotated[str, Field(min_length=1, max_length=1000)] | None = None
    fix: str | None = Field(default=None, min_length=1, max_length=512)
    spans: tuple[PublicRunSpan, ...] | None = Field(default=None, max_length=3)
    evidence_refs: tuple[PublicRunEvidenceRef, ...] | None = Field(default=None, max_length=8)

    @field_validator("spans", "evidence_refs", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicRunQuestion(RunResponseModel):
    """The one question to put to the user (the deciding one first) and why it is open."""

    ref: str = Field(pattern=_ITEM_REF)
    question: str = Field(min_length=1, max_length=512)
    why: str = Field(min_length=1, max_length=512)
    spans: tuple[PublicRunSpan, ...] | None = Field(default=None, max_length=3)
    evidence_refs: tuple[PublicRunEvidenceRef, ...] | None = Field(default=None, max_length=8)

    @field_validator("spans", "evidence_refs", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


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
    """What the Run did not check or could not cover, with its severity and the step to take."""

    ref: str = Field(
        max_length=256,
        pattern=r"^limitation:[A-Za-z0-9_./:-]{1,244}$",
        validation_alias=AliasChoices("ref", "limitation_ref"),
    )
    summary: str = Field(min_length=1, max_length=512)
    severity: Severity | None = None
    instruction: str | None = Field(default=None, min_length=1, max_length=512)
    spans: tuple[PublicRunSpan, ...] | None = Field(default=None, max_length=3)
    evidence_refs: tuple[PublicRunEvidenceRef, ...] | None = Field(default=None, max_length=8)

    @field_validator("spans", "evidence_refs", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicRunChangeItem(RunResponseModel):
    """A finding of a rerun comparison: its ref and a short label (absent when the earlier Run's text is not available)."""

    ref: str = Field(pattern=_ITEM_REF)
    label: str | None = Field(default=None, min_length=1, max_length=256)


class PublicRunResolvedFinding(RunResponseModel):
    """Older results: a finding that no longer stands, as its category and the quoted place it sat at."""

    category: FindingCategory | None = None
    location: str | None = Field(default=None, min_length=1, max_length=256)


class PublicRunChanges(RunResponseModel):
    """What a rerun changed about the findings of the Run it revises; all three lists are always stated.

    Older results have no `status` and state `open` and `new` as bare finding refs.
    """

    status: Literal["complete", "partial", "unavailable"] | None = None
    resolved: tuple[PublicRunChangeItem | PublicRunResolvedFinding, ...] = Field(max_length=128)
    open: tuple[PublicRunChangeItem | FindingRef, ...] = Field(max_length=128)
    new: tuple[PublicRunChangeItem | FindingRef, ...] = Field(max_length=128)

    @field_validator("resolved", "open", "new", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicRunCitationCoverage(RunResponseModel):
    """How far the cited web sources were checked: counts, open obligations by closed reason, limitation groups."""

    occurrences_total: int = Field(ge=0, le=100_000)
    occurrences_open: int = Field(ge=0, le=100_000)
    obligations_total: int = Field(ge=0, le=100_000)
    obligations_closed: int = Field(ge=0, le=100_000)
    obligations_open_by_reason: dict[str, int]
    groups: tuple[dict[str, object], ...] = Field(max_length=64)

    @field_validator("groups", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class PublicRunCitationCoverageBlock(RunResponseModel):
    """Present only when the Run checked cited web sources."""

    citations: PublicRunCitationCoverage


class PublicRunLegalNotice(RunResponseModel):
    """The owner has not accepted the current terms and privacy policy; the Run is not affected."""

    code: Literal["legal_acceptance_pending"] = "legal_acceptance_pending"
    accept_url: str = Field(
        min_length=1, max_length=512, pattern="^https?://[^\\x00-\\x20\\x7f<>\"']+$"
    )
    terms_version: str = Field(min_length=1, max_length=64)
    privacy_version: str = Field(min_length=1, max_length=64)


class PublicRunResponse(RunResponseModel):
    """Summary of a Run: terminal runs carry the verdict, non-terminal ones `next_action` and a hint."""

    run_id: str = Field(pattern=r"^run_[A-Za-z0-9_-]{3,128}$")
    status: RunStatus
    acceptance_decision: PublicDecision | None = None
    reason: str | None = Field(default=None, max_length=128)
    next_action: str | None = Field(default=None, max_length=256)
    hint: str | None = Field(default=None, min_length=1, max_length=1000)
    # The reviewer's reply (plain display text) on a new-core result.
    message: str | None = Field(
        default=None, min_length=1, max_length=600, pattern=r"^[^\x00-\x1f<>]+$"
    )
    findings: tuple[PublicRunFinding, ...] | None = Field(default=None, max_length=128)
    questions: tuple[PublicRunQuestion, ...] = Field(default=(), max_length=32)
    billing: PublicRunBilling | None = None
    limitations: tuple[PublicRunLimitation, ...] = Field(default=(), max_length=64)
    standards: tuple[PublicRunStandard, ...] | None = Field(default=None, max_length=16)
    learning: PublicRunLearning | None = None
    eta_seconds: int | None = Field(default=None, ge=0, le=86_400)
    changes: PublicRunChanges | None = None
    coverage: PublicRunCitationCoverageBlock | None = None
    legal_notice: PublicRunLegalNotice | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, value: object) -> object:
        return RunStatus(value) if isinstance(value, str) else value

    @field_validator("acceptance_decision", mode="before")
    @classmethod
    def _acceptance_decision(cls, value: object) -> object:
        return PublicDecision(value) if isinstance(value, str) else value

    @field_validator(
        "findings",
        "limitations",
        "standards",
        "questions",
        mode="before",
    )
    @classmethod
    def _collections(cls, value: object) -> object:
        return coerce_tuple(value)
