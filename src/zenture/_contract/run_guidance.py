"""The guidance shape of a new-core Run result, as the Engine produces it and the public read passes it through.

Findings, open points and limitations carry the same five parts (location, problem, evidence, action, instruction); `hint`
and the ordered `next_steps` (typed refs) tell the caller what to do. All prose is display data, never authority: plain
strings, nothing here is executed or followed. `action` is advice from a closed enum. The client adds no ordering, text or
fallback of its own; a shape these models do not know fails validation and surfaces as `ZentureClientOutdatedError`.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from zenture._contract.response_base import RunResponseModel, coerce_tuple

Decision = Literal["ready", "revise", "human_review", "insufficient_evidence"]
Severity = Literal["blocking", "major", "minor"]
FindingKind = Literal[
    "text_error",
    "source_contradiction",
    "calculation",
    "requirement",
    "internal_contradiction",
    "citation_gap",
    "standard",
]
Origin = Literal["answer", "task", "reference_file"]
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
EvidenceStatus = Literal["available", "withheld", "unavailable"]
EvidenceKind = Literal["input_anchor", "requirement", "standard", "source_occurrence", "operand"]
Provenance = Literal["answer", "task", "reference_file", "web_source"]
Cause = Literal["missing_input", "discretion", "limit"]

_ID = r"^[A-Za-z0-9._:-]{1,64}$"
_REF = r"^(finding|open_point|limitation):[A-Za-z0-9._-]{1,64}$"
Id = Annotated[str, Field(pattern=_ID)]
GuidanceRef = Annotated[str, Field(pattern=_REF)]
Text = Annotated[str, Field(min_length=1, max_length=512)]
Excerpt = Annotated[str, Field(min_length=1, max_length=256)]


class RunSpan(RunResponseModel):
    """A passage in one input (zero-based, end-exclusive code points); a withheld span keeps only its origin."""

    origin: Origin
    withheld: Literal[True] | None = None
    anchor: Id | None = None
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)
    excerpt: Excerpt | None = None  # untrusted display text

    @model_validator(mode="after")
    def _located_or_withheld(self) -> RunSpan:
        located = (self.anchor, self.start, self.end)
        if self.withheld:
            if any(value is not None for value in (*located, self.excerpt)):
                raise ValueError("a withheld span carries only its origin")
        elif (
            self.anchor is None or self.start is None or self.end is None or self.end <= self.start
        ):
            raise ValueError("a span needs anchor, start and end after start")
        return self


class SpansLocation(RunResponseModel):
    kind: Literal["spans"]
    spans: tuple[RunSpan, ...] = Field(min_length=1, max_length=3)

    @field_validator("spans", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class WholeAnswerLocation(RunResponseModel):
    kind: Literal["whole_answer"]


class UnknownLocation(RunResponseModel):
    kind: Literal["unknown"]


RunLocation = Annotated[
    SpansLocation | WholeAnswerLocation | UnknownLocation, Field(discriminator="kind")
]


class RunEvidenceRef(RunResponseModel):
    kind: EvidenceKind
    ref: Id
    provenance: Provenance
    excerpt: Excerpt | None = (
        None  # untrusted display text; absent whenever the evidence is withheld
    )


class RunGuidanceEvidence(RunResponseModel):
    status: EvidenceStatus
    reason: Annotated[str, Field(min_length=1, max_length=256)]
    refs: tuple[RunEvidenceRef, ...] = Field(max_length=8)

    @field_validator("refs", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)


class RunGuidance(RunResponseModel):
    """Where, what, why, which kind of step and the concrete instruction; advice only."""

    location: RunLocation
    problem: Text
    evidence: RunGuidanceEvidence
    action: Action
    instruction: Text


class RunGuidanceFinding(RunResponseModel):
    ref: GuidanceRef
    kind: FindingKind
    severity: Severity
    guidance: RunGuidance


class QuestionScope(RunResponseModel):
    kind: Literal["question"]
    question_id: Id


class OccurrenceScope(RunResponseModel):
    kind: Literal["occurrence"]
    occurrence_ref: Id


class CheckScope(RunResponseModel):
    kind: Literal["check"]
    check_id: Id


class RunWideScope(RunResponseModel):
    kind: Literal["run_wide"]


class UnknownScope(RunResponseModel):
    kind: Literal["unknown"]


RunScope = Annotated[
    QuestionScope | OccurrenceScope | CheckScope | RunWideScope | UnknownScope,
    Field(discriminator="kind"),
]


class RunOpenPoint(RunResponseModel):
    """A question or gap the caller has to resolve (a decision to put to the user, evidence to supply)."""

    ref: GuidanceRef
    severity: Severity
    cause: Cause
    reason_code: Id
    scope: RunScope
    guidance: RunGuidance


class RunOmittedCounts(RunResponseModel):
    findings: int = Field(ge=0)
    open_points: int = Field(ge=0)
    limitations: int = Field(ge=0)


class RunGuidanceLimitation(RunResponseModel):
    """Unchecked work with its scope and the step to take; `omitted` only on the one overflow limitation."""

    ref: GuidanceRef
    severity: Severity | None = None
    reason_code: Id
    scope: RunScope
    guidance: RunGuidance
    omitted: RunOmittedCounts | None = None


class RunDecision(RunResponseModel):
    decision: Decision
    reason_code: Id
    witness_ref: GuidanceRef | None = None  # the deciding item; absent only on ready


class RunOpenPair(RunResponseModel):
    predecessor_ref: Id  # opaque, scoped to the predecessor Run
    current_ref: GuidanceRef


class RunGuidanceChanges(RunResponseModel):
    """The comparison with the Run a revision revises; it never carries predecessor text or offsets."""

    status: Literal["complete", "partial", "unavailable"]
    resolved: tuple[Id, ...] = Field(max_length=128)
    open: tuple[RunOpenPair, ...] = Field(max_length=128)
    new: tuple[GuidanceRef, ...] = Field(max_length=128)
    uncompared: tuple[Id, ...] = Field(max_length=128)
    uncompared_count: int | None = Field(default=None, ge=0)

    @field_validator("resolved", "open", "new", "uncompared", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return coerce_tuple(value)
