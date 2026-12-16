"""The guidance shape of a new-core Run result: one model over REST and MCP, sync and async, pass-through, no echo on mismatch."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

from zenture import AsyncZentureClient, ZentureClient
from zenture._contract import PublicRunLimitation, PublicRunResponse
from zenture._contract.run_guidance import (
    RunGuidanceFinding,
    RunGuidanceLimitation,
    SpansLocation,
)
from zenture._mcp import PRODUCT_TOOL_NAMES, AsyncMcpClient, McpClient
from zenture.errors import ZentureAPIError, ZentureClientOutdatedError, ZentureError

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "run_guidance"
RUN_ID = "run_33333333333343338333333333333333"
API_KEY = "zt_" + "live_" + "client_123"
UPDATE = "Update the zenture client package."


def _load(name: str) -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((FIXTURES / f"{name}.json").read_text("utf-8")))


def _cases(name: str) -> list[tuple[str, dict[str, Any]]]:
    return [(case["name"], case["result"]) for case in _load(name)["cases"]]


ALL_CASES = (
    _cases("f6_journey")
    + _cases("f3_withholding")
    + _cases("f4_revision")
    + [("f5_overflow", _load("f5_budget")["overflow_example"])]
)


def _wire(result: Mapping[str, object]) -> dict[str, Any]:
    return {"run_id": RUN_ID, "status": "completed", **result}


@dataclass
class _Structured:
    structured_content: object
    is_error: bool = False


@dataclass
class _Text:
    type: str
    text: str


@dataclass
class _TextOnly:
    content: list[_Text]
    is_error: bool = False


def _tool_result(payload: object, *, as_text: bool) -> object:
    if as_text:
        return _TextOnly([_Text("text", json.dumps(payload))])
    return _Structured(payload)


class _McpTransport:
    def __init__(self, payload: object, *, as_text: bool = False) -> None:
        self.payload = payload
        self.as_text = as_text

    def list_tools(self) -> object:
        return {"tools": [{"name": name} for name in PRODUCT_TOOL_NAMES]}

    def call_tool(self, name: str, arguments: Mapping[str, object]) -> object:
        del name, arguments
        return _tool_result(self.payload, as_text=self.as_text)


class _AsyncMcpTransport:
    def __init__(self, payload: object, *, as_text: bool = False) -> None:
        self.payload = payload
        self.as_text = as_text

    async def list_tools(self) -> object:
        return {"tools": [{"name": name} for name in PRODUCT_TOOL_NAMES]}

    async def call_tool(self, name: str, arguments: Mapping[str, object]) -> object:
        del name, arguments
        return _tool_result(self.payload, as_text=self.as_text)


def _rest_sync(payload: object) -> PublicRunResponse:
    client = ZentureClient(
        api_key=API_KEY,
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=payload))
        ),
        max_retries=0,
    )
    return client.runs.get(RUN_ID, view="full")


async def _rest_async(payload: object) -> PublicRunResponse:
    client = AsyncZentureClient(
        api_key=API_KEY,
        http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=payload))
        ),
        max_retries=0,
    )
    return await client.runs.get(RUN_ID, view="full")


def _mcp_sync(payload: object, *, as_text: bool = False) -> PublicRunResponse:
    return McpClient(_McpTransport(payload, as_text=as_text)).get_run(RUN_ID).run


async def _mcp_async(payload: object, *, as_text: bool = False) -> PublicRunResponse:
    read = await AsyncMcpClient(_AsyncMcpTransport(payload, as_text=as_text)).get_run(RUN_ID)
    return read.run


async def _every_path(payload: object) -> list[PublicRunResponse]:
    return [
        _rest_sync(payload),
        await _rest_async(payload),
        _mcp_sync(payload),
        _mcp_sync(payload, as_text=True),
        await _mcp_async(payload),
        await _mcp_async(payload, as_text=True),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "result"), ALL_CASES, ids=[name for name, _ in ALL_CASES])
async def test_a_journey_result_reads_to_the_identical_model_on_every_path(
    name: str, result: dict[str, Any]
) -> None:
    del name
    payload = _wire(result)

    runs = await _every_path(payload)

    assert all(run == runs[0] for run in runs)
    # Passed through unchanged: nothing re-sorted, appended, dropped or invented.
    assert runs[0].model_dump(mode="json", exclude_none=True) == {"mentions": [], **payload}


@pytest.mark.asyncio
async def test_the_calling_agent_gets_verdict_findings_and_ordered_next_steps() -> None:
    result = dict(_cases("f6_journey"))["mixed_revise_and_unchecked_scope"]

    run = (await _every_path(_wire(result)))[0]

    assert run.decision is not None
    assert run.decision.decision == "revise"
    assert run.decision.witness_ref == "finding:z-edit"
    assert run.next_steps == ("finding:z-edit", "limitation:chk-refund", "finding:a-minor")
    assert [f.ref for f in cast("tuple[RunGuidanceFinding, ...]", run.findings)] == [
        "finding:a-minor",
        "finding:z-edit",
    ]
    limitation = run.limitations[0]
    assert isinstance(limitation, RunGuidanceLimitation)
    assert limitation.guidance.action == "check_scope"


def test_a_contradiction_keeps_both_spans_and_a_withheld_span_only_its_origin() -> None:
    pair = _rest_sync(_wire(dict(_cases("f6_journey"))["internal_contradiction_pair_mietvertrag"]))
    withheld = _rest_sync(
        _wire(dict(_cases("f3_withholding"))["task_withheld_paired_with_safe_answer_half"])
    )

    pair_location = cast(
        "RunGuidanceFinding", cast("tuple[Any, ...]", pair.findings)[0]
    ).guidance.location
    withheld_location = cast(
        "RunGuidanceFinding", cast("tuple[Any, ...]", withheld.findings)[0]
    ).guidance.location
    assert isinstance(pair_location, SpansLocation)
    assert [(s.start, s.end) for s in pair_location.spans] == [(80, 140), (410, 462)]
    assert isinstance(withheld_location, SpansLocation)
    task = withheld_location.spans[1]
    assert (task.origin, task.withheld, task.anchor, task.start, task.end, task.excerpt) == (
        "task",
        True,
        None,
        None,
        None,
        None,
    )


@pytest.mark.asyncio
async def test_injected_source_prose_stays_plain_display_strings_on_every_path() -> None:
    fixture = _load("f2_injected_source")
    injected = fixture["injected_text"]

    for run in await _every_path(_wire(fixture["result"])):
        finding = cast("RunGuidanceFinding", cast("tuple[Any, ...]", run.findings)[0])
        spans = cast("SpansLocation", finding.guidance.location).spans
        prose = [
            run.summary,
            run.hint,
            finding.guidance.problem,
            finding.guidance.instruction,
            finding.guidance.evidence.reason,
            finding.guidance.evidence.refs[0].excerpt,
            spans[0].excerpt,
        ]
        assert prose == [injected] * 7
        assert all(type(text) is str for text in prose)
        assert finding.guidance.action == "align_with_source"  # advice from a closed enum only


def _crafted_variants() -> list[tuple[str, dict[str, Any]]]:
    base = _wire(dict(_cases("f6_journey"))["text_error"])
    marker = "CRAFTED-MARKER-4471"

    def with_guidance(**changes: object) -> dict[str, Any]:
        payload = copy.deepcopy(base)
        payload["findings"][0]["guidance"].update(changes)
        return payload

    return [
        ("unknown_action", with_guidance(action=marker)),
        ("unknown_location_kind", with_guidance(location={"kind": marker})),
        ("finding_without_guidance", {**base, "findings": [{"ref": "finding:x", "kind": marker}]}),
        ("unknown_decision", {**base, "decision": {"decision": marker, "reason_code": "x"}}),
        ("bad_next_step_ref", {**base, "next_steps": [marker]}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "payload"), _crafted_variants(), ids=[name for name, _ in _crafted_variants()]
)
async def test_an_unknown_shape_raises_client_outdated_without_echoing_the_response(
    name: str, payload: dict[str, Any]
) -> None:
    del name
    failures: list[BaseException] = []
    with pytest.raises(ZentureClientOutdatedError) as rest_sync:
        _rest_sync(payload)
    with pytest.raises(ZentureClientOutdatedError) as mcp_structured:
        _mcp_sync(payload)
    with pytest.raises(ZentureClientOutdatedError) as mcp_text:
        _mcp_sync(payload, as_text=True)
    failures += [rest_sync.value, mcp_structured.value, mcp_text.value]
    with pytest.raises(ZentureClientOutdatedError) as rest_async:
        await _rest_async(payload)
    with pytest.raises(ZentureClientOutdatedError) as mcp_async:
        await _mcp_async(payload)
    failures += [rest_async.value, mcp_async.value]

    for failure in failures:
        error = cast("ZentureClientOutdatedError", failure)
        assert error.code == "client_outdated"
        assert error.message == UPDATE
        assert str(error) == UPDATE
        assert "CRAFTED" not in repr(error) + str(error.args)
        assert error.__cause__ is None
        assert error.__suppress_context__ or error.__context__ is None


def test_client_outdated_is_the_shape_error_for_rest_and_mcp_callers_alike() -> None:
    error = ZentureClientOutdatedError()
    expected = _load("f1_update_hint")["sdk_response_shape_error"]

    assert (error.code, error.message) == (expected["code"], expected["message"])
    assert isinstance(error, ZentureError)


def test_the_rest_request_not_understood_envelope_tells_the_caller_to_update() -> None:
    envelope = _load("f1_update_hint")["rest_request_not_understood"]
    client = ZentureClient(
        api_key=API_KEY,
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda _request: httpx.Response(400, json=envelope))
        ),
        max_retries=0,
    )

    with pytest.raises(ZentureAPIError) as caught:
        client.runs.get(RUN_ID)

    assert caught.value.error_code == "request_not_understood"
    assert caught.value.message == UPDATE
    assert caught.value.retryable is False


def test_a_legacy_result_keeps_its_flat_finding_fields_and_has_no_guidance() -> None:
    legacy = {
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
                "fix": "State 3.1 million or cite a source.",
            }
        ],
        "limitations": [
            {"limitation_ref": "limitation:l1", "summary": "Figure 2 was not checked."}
        ],
        "changes": {
            "resolved": [{"category": "unsupported", "location": "paragraph 1"}],
            "open": ["finding:f1"],
            "new": [],
        },
    }

    for run in (_rest_sync(legacy), _mcp_sync(legacy)):
        assert run.decision is None
        assert run.next_steps == ()
        assert run.open_points == ()
        finding = cast("tuple[Any, ...]", run.findings)[0]
        assert not isinstance(finding, RunGuidanceFinding)
        assert (finding.proven, finding.fix) == (True, "State 3.1 million or cite a source.")
        limitation = run.limitations[0]
        assert isinstance(limitation, PublicRunLimitation)
        assert limitation.summary == "Figure 2 was not checked."
        assert run.changes is not None
        assert run.changes.open == ("finding:f1",)


def test_the_reviewer_message_and_its_mentions_read_as_plain_text_and_typed_refs() -> None:
    base = _wire(dict(_cases("f6_journey"))["text_error"])
    reply = "Replace Wednesday with Tuesday. Then offer a re-check."
    payload = {**base, "message": reply, "mentions": ["finding:text-1"]}

    for run in (_rest_sync(payload), _mcp_sync(payload)):
        assert (run.message, run.mentions) == (reply, ("finding:text-1",))

    with pytest.raises(ZentureClientOutdatedError):
        _rest_sync({**payload, "message": "x" * 601})
    with pytest.raises(ZentureClientOutdatedError):
        _rest_sync({**payload, "mentions": ["not-a-ref"]})
