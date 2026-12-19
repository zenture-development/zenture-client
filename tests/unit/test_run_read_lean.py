"""The lean Run read: verdict, findings with evidence, billing, standards; strict bounds; REST read."""

from __future__ import annotations

import httpx
import pytest
from pydantic import ValidationError

from zenture import ZentureClient
from zenture._contract import (
    PublicChangeItem,
    PublicGuidanceChanges,
    PublicGuidanceFinding,
    PublicGuidanceLimitation,
    PublicRunFinding,
    PublicRunResponse,
)

RUN_ID = "run_33333333333343338333333333333333"
STANDARD_ID = "11111111-1111-4111-8111-111111111111"


def _terminal() -> dict[str, object]:
    return {
        "run_id": RUN_ID,
        "status": "completed",
        "acceptance_decision": "revise",
        "reason": "figure_unsupported",
        "next_action": "revise_answer",
        "hint": "Source the revenue figure or remove it.",
        "findings": [
            {
                "ref": "finding:f1",
                "proven": True,
                "category": "unsupported",
                "location": "paragraph 2",
                "problem": "The figure 4.2 million has no source.",
                "evidence": {
                    "url": "https://example.org/report",
                    "excerpt": "revenue was 3.1 million",
                },
                "fix": "State 3.1 million or cite a source.",
            },
            {
                "ref": "finding:f2",
                "proven": False,
                "problem": "The file claim could not be confirmed.",
                "evidence": {"excerpt": "Total: 12", "untrusted_file_text": True},
            },
        ],
        "billing": {"status": "pending"},
        "standards": [{"standard_id": STANDARD_ID, "result": "violated"}],
        "learning": {"essence": "Name your sources."},
    }


def test_a_terminal_run_exposes_the_lean_verdict_fields() -> None:
    run = PublicRunResponse.model_validate(_terminal())

    assert run.acceptance_decision is not None
    assert run.acceptance_decision.value == "revise"
    assert (run.reason, run.next_action, run.hint) == (
        "figure_unsupported",
        "revise_answer",
        "Source the revenue figure or remove it.",
    )
    assert run.findings is not None
    web, file = run.findings
    assert isinstance(web, PublicRunFinding)
    assert isinstance(file, PublicRunFinding)
    assert (web.category, web.proven, web.fix) == (
        "unsupported",
        True,
        "State 3.1 million or cite a source.",
    )
    assert web.evidence is not None
    assert web.evidence.url == "https://example.org/report"
    assert file.evidence is not None
    assert file.evidence.untrusted_file_text is True
    assert file.evidence.url is None
    assert run.billing is not None
    assert (run.billing.status, run.billing.amount) == ("pending", None)
    assert run.billing.unit == "credits"
    assert run.standards is not None
    assert run.standards[0].result == "violated"
    assert run.learning is not None
    assert run.learning.essence == "Name your sources."


def test_a_non_terminal_run_carries_only_status_next_action_hint_and_eta() -> None:
    run = PublicRunResponse.model_validate(
        {
            "run_id": RUN_ID,
            "status": "running",
            "next_action": "get_run",
            "hint": "Read again.",
            "eta_seconds": 40,
        }
    )

    assert run.acceptance_decision is None
    assert run.findings is None
    assert run.billing is None
    assert (run.next_action, run.eta_seconds) == ("get_run", 40)


def _guidance() -> dict[str, object]:
    span = {"origin": "answer", "start": 0, "end": 9}
    evidence_ref = {"kind": "input_anchor", "ref": "anchor:1", "provenance": "answer"}
    return {
        "message": "Two figures need a source before this can go out.",
        "findings": [
            {
                "ref": "finding:g1",
                "category": "unsupported",
                "severity": "blocking",
                "action": "supply_evidence",
                "proven": True,
                "problem": "The revenue figure has no source.",
                "location": "paragraph 2",
                "evidence": "No cited source states 4.2 million.",
                "fix": "Cite the filing or remove the figure.",
                "spans": [span],
                "evidence_refs": [evidence_ref],
            }
        ],
        "limitations": [
            {
                "ref": "limitation:l1",
                "summary": "The attached table was not read.",
                "instruction": "Paste the table as text.",
            }
        ],
        "questions": [
            {"ref": "open_point:q1", "question": "Which fiscal year?", "why": "Two years differ."}
        ],
        "legal_notice": {
            "accept_url": "https://ai.zenture.app/legal",
            "terms_version": "2026-12",
            "privacy_version": "2026-12",
        },
        "coverage": {
            "citations": {
                "occurrences_total": 3,
                "occurrences_open": 1,
                "obligations_total": 3,
                "obligations_closed": 2,
                "obligations_open_by_reason": {"source_unreachable": 1},
                "groups": [{"reason": "source_unreachable"}],
            }
        },
        "changes": {
            "status": "partial",
            "resolved": [{"ref": "finding:f0", "label": "Old figure"}],
            "open": [{"ref": "finding:g1"}],
            "new": [],
        },
    }


def test_a_guidance_run_exposes_findings_questions_message_coverage_and_changes() -> None:
    run = PublicRunResponse.model_validate({**_terminal(), **_guidance()})

    assert run.message == "Two figures need a source before this can go out."
    assert run.findings is not None
    first = run.findings[0]
    assert isinstance(first, PublicGuidanceFinding)
    assert first.action == "supply_evidence"
    assert first.evidence_refs is not None
    assert first.evidence_refs[0].kind == "input_anchor"
    limitation = run.limitations[0]
    assert isinstance(limitation, PublicGuidanceLimitation)
    assert limitation.instruction == "Paste the table as text."
    assert run.questions is not None
    assert run.questions[0].question == "Which fiscal year?"
    assert run.coverage is not None
    assert run.coverage.citations.obligations_open_by_reason == {"source_unreachable": 1}
    assert run.legal_notice is not None
    assert run.legal_notice.code == "legal_acceptance_pending"
    assert isinstance(run.changes, PublicGuidanceChanges)
    assert run.changes.status == "partial"
    assert run.changes.resolved[0].label == "Old figure"


def test_the_legacy_read_has_no_guidance_parts_and_criteria_are_gone() -> None:
    run = PublicRunResponse.model_validate(_terminal())

    assert (run.message, run.questions, run.coverage) == (None, None, None)
    assert not hasattr(run, "criteria")
    assert not hasattr(run, "statements")


def test_a_revision_run_exposes_what_changed_about_its_predecessor_findings() -> None:
    run = PublicRunResponse.model_validate(
        {
            **_terminal(),
            "changes": {
                "resolved": [{"category": "calculation", "location": "table 1"}],
                "open": ["finding:f1"],
                "new": [],
            },
        }
    )

    assert run.changes is not None
    assert not isinstance(run.changes, PublicGuidanceChanges)
    resolved = run.changes.resolved
    assert [(r.category, r.location) for r in resolved if not isinstance(r, PublicChangeItem)] == [
        ("calculation", "table 1")
    ]
    assert (run.changes.open, run.changes.new) == (("finding:f1",), ())
    assert PublicRunResponse.model_validate(_terminal()).changes is None


@pytest.mark.parametrize(
    "patch",
    [
        {"acceptance_decision": "approved"},
        {"changes": {"resolved": [], "open": ["not-a-finding-ref" * 20], "new": []}},
        {"changes": {"resolved": [{"category": "task_requirement"}], "open": [], "new": []}},
        {"findings": [{"ref": "finding:f1", "proven": True, "problem": "x", "category": "other"}]},
        {
            "findings": [
                {
                    "ref": "finding:f1",
                    "proven": True,
                    "problem": "x",
                    "evidence": {"untrusted_file_text": False},
                }
            ]
        },
        {"billing": {"status": "settled", "amount": "1,5"}},
        {"standards": [{"standard_id": STANDARD_ID, "result": "not_applied"}]},
        {"status": "unknown"},
        {"questions": [{"ref": "finding:q1", "question": "Q?", "why": "W"}]},
        {"message": "<b>bold</b>"},
        {"coverage": {"citations": {"occurrences_total": 1}}},
    ],
)
def test_values_outside_the_published_contract_are_rejected(patch: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PublicRunResponse.model_validate({**_terminal(), **patch})


def test_rest_get_returns_the_lean_run_read() -> None:
    client = ZentureClient(
        api_key="zt_" + "live_" + "client_123",
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=_terminal()))
        ),
        max_retries=0,
    )

    run = client.runs.get(RUN_ID, view="full")

    assert run.reason == "figure_unsupported"
    assert run.findings is not None
    assert run.findings[0].ref == "finding:f1"
