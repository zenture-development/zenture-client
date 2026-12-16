"""What a Run did not check: `limitations` on the Run read, always present and in the Engine's order."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from zenture._contract import PublicRunLimitation, PublicRunResponse

RUN_ID = "run_33333333333343338333333333333333"
LIMITATIONS = [
    {
        "limitation_ref": "limitation:aggregate-not-checked-figure-2",
        "summary": "Figure 2 was not checked.",
    },
    {
        "limitation_ref": "limitation:aggregate-coverage-incomplete-1",
        "summary": "Part of the answer was not covered.",
    },
]


def _read(**extra: object) -> PublicRunResponse:
    return PublicRunResponse.model_validate(
        {"run_id": RUN_ID, "status": "completed", "acceptance_decision": "revise", **extra}
    )


def test_two_limitations_keep_the_engines_order() -> None:
    run = _read(limitations=LIMITATIONS)

    assert [
        (item.limitation_ref, item.summary)
        for item in run.limitations
        if isinstance(item, PublicRunLimitation)
    ] == [(item["limitation_ref"], item["summary"]) for item in LIMITATIONS]


def test_no_limitations_read_as_an_empty_tuple() -> None:
    assert _read(limitations=[]).limitations == ()


def test_an_older_backend_without_the_key_reads_as_empty_without_error() -> None:
    run = _read()

    assert run.limitations == ()
    assert "limitations" in run.model_dump()


def test_a_limitation_with_a_foreign_ref_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _read(limitations=[{"limitation_ref": "finding:x", "summary": "s"}])


def test_a_limitation_without_summary_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _read(limitations=[{"limitation_ref": "limitation:x", "summary": ""}])
