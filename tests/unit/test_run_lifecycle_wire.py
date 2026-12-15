"""The SDK on the queue-first Run lifecycle, against a scripted server that speaks the Backend's wire.

The scripted server and its frames (the Backend's real shapes) live in `_run_wire`.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

import httpx
import pytest
from _run_wire import (
    API_KEY,
    KEY,
    RUN_ID,
    frame,
    queued_run,
    saturation_503,
    sse,
    story,
    synthesized,
)

from zenture import AsyncZentureClient, ZentureClient
from zenture._contract import PublicRunEvent
from zenture.errors import ZentureAPIError

if TYPE_CHECKING:
    from collections.abc import Callable


def _client(handler: Callable[[httpx.Request], httpx.Response], **kwargs: object) -> ZentureClient:
    return ZentureClient(
        api_key=API_KEY,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        **kwargs,  # type: ignore[arg-type]
    )


def _events(client: ZentureClient) -> list[PublicRunEvent]:
    """All `run.event`s of one listen (no heartbeats or stream errors are scripted)."""

    return [m for m in client.runs.iter_events(RUN_ID, timeout=10) if isinstance(m, PublicRunEvent)]


def _reconnecting_events(client: ZentureClient) -> list[PublicRunEvent]:
    """Like `_events` with a deadline far enough out that a dropped connection is re-opened at once."""

    listened = client.runs.iter_events(RUN_ID, timeout=120, initial_interval=0.0, max_interval=0.0)
    return [m for m in listened if isinstance(m, PublicRunEvent)]


def test_start_is_one_call_with_the_raw_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, json=queued_run())

    client = _client(handler, max_retries=0)
    run = client.runs.run(
        task="Review this answer.",
        artifact={"type": "text", "value": "Selected answer"},
        idempotency_key=KEY,
        predecessor_run_id="run_44444444444444448444444444444444",
        reference_file="art_ref12345",
        learning_context="private",
        wait=5,
    )
    client.close()

    assert run.run_id == RUN_ID
    assert [(r.method, r.url.path) for r in seen] == [("POST", "/v1/runs")]
    assert seen[0].headers["idempotency-key"] == KEY
    assert seen[0].headers["prefer"] == "wait=5"
    assert json.loads(seen[0].content) == {
        "task": "Review this answer.",
        "artifact": {"type": "text", "value": "Selected answer"},
        "reference_file": {"type": "zenture_ref", "value": "art_ref12345"},
        "learning_context": "private",
        "predecessor_run_id": "run_44444444444444448444444444444444",
    }


@pytest.mark.asyncio
async def test_async_start_is_one_call_with_the_raw_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, json=queued_run())

    client = AsyncZentureClient(
        api_key=API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    run = await client.runs.run(
        task="Review this answer.",
        artifact={"type": "text", "value": "Selected answer"},
        idempotency_key=KEY,
    )
    await client.aclose()

    assert run.run_id == RUN_ID
    assert [(r.method, r.url.path) for r in seen] == [("POST", "/v1/runs")]
    assert seen[0].headers["idempotency-key"] == KEY


def test_prepare_and_create_are_gone() -> None:
    client = _client(lambda request: httpx.Response(404))
    async_client = AsyncZentureClient(api_key=API_KEY)
    for runs in (client.runs, async_client.runs):
        assert not hasattr(runs, "prepare")
        assert not hasattr(runs, "create")
    client.close()


def test_full_queue_503_is_retried_with_the_same_key_after_the_capped_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import zenture._transport.sync as sync_transport

    sleeps: list[float] = []
    monkeypatch.setattr(
        sync_transport,
        "time",
        SimpleNamespace(monotonic=lambda: 0.0, sleep=sleeps.append),
    )
    keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers["idempotency-key"])
        if len(keys) == 1:
            return saturation_503()
        return httpx.Response(202, json=queued_run())

    client = _client(handler, max_retries=1)
    run = client.runs.run(
        task="Review this answer.",
        artifact={"type": "text", "value": "Selected answer"},
        idempotency_key=KEY,
    )
    client.close()

    assert run.status.value == "queued"
    assert keys == [KEY, KEY]
    # Retry-After 30 is honored up to the configured max backoff (8 s by default)
    assert sleeps == [8.0]


def test_full_queue_503_surfaces_the_retry_hint_when_not_retried() -> None:
    client = _client(lambda request: saturation_503(), max_retries=0)
    with pytest.raises(ZentureAPIError) as raised:
        client.runs.run(
            task="Review this answer.",
            artifact={"type": "text", "value": "Selected answer"},
            idempotency_key=KEY,
        )
    client.close()

    assert raised.value.status_code == 503
    assert raised.value.retry_after == 30.0
    assert raised.value.retry_after_seconds == 30
    assert raised.value.reason is None
    assert raised.value.next_action is None
    assert raised.value.retryable is True


def test_an_error_next_action_is_not_length_capped() -> None:
    long_action = "read the documentation and retry " * 20  # the Backend sends an unbounded string
    body = {
        "error": {
            "code": "invalid_request",
            "message": "Public Run request failed.",
            "retryable": False,
            "reason": None,
            "next_action": long_action,
        },
        "request_id": "req_00000000000000000000000000000000",
    }
    client = _client(lambda request: httpx.Response(400, json=body), max_retries=0)
    with pytest.raises(ZentureAPIError) as raised:
        client.runs.run(
            task="Review this answer.",
            artifact={"type": "text", "value": "Selected answer"},
            idempotency_key=KEY,
        )
    client.close()

    assert raised.value.next_action == long_action


def test_events_arrive_typed_from_queued_to_billing_settled() -> None:
    client = _client(lambda request: sse(*story()))

    events = _events(client)
    client.close()

    assert [event.message_key for event in events] == [
        "run.status.queued",
        "run.status.running",
        "run.step.comprehend",
        "run.step.analyze",
        "run.step.analyze",
        "run.step.analyze",
        "run.step.conclude",
        "run.status.completed",
        "run.billing.settled",
    ]
    assert [event.step for event in events] == [
        None, None, "comprehend", "analyze", "analyze", "analyze", "conclude", None, None,
    ]  # fmt: skip
    analyze = [event.progress for event in events if event.step == "analyze"]
    assert [(p.done, p.total) for p in analyze if p is not None] == [(0, 2), (1, 2), (2, 2)]
    assert all(event.progress is None for event in events if event.step != "analyze")
    assert [event.progress_percent for event in events] == [
        None, None, 10, 10, 50, 90, 95, None, None,
    ]  # fmt: skip
    sequences = [event.sequence for event in events]
    assert sequences == sorted(set(sequences))
    assert events[-1].is_billing_settled
    assert not events[-2].is_billing_settled


def test_step_labels_follow_the_language() -> None:
    client = _client(lambda request: sse(*story()))
    events = _events(client)
    client.close()
    analyze = events[4]
    conclude = events[6]

    assert analyze.label("en") == "Checking the answer (1/2)"
    assert analyze.label("de") == "Antwort wird geprüft (1/2)"
    assert analyze.label("de-DE") == "Antwort wird geprüft (1/2)"
    assert conclude.label("en") == "Concluding"
    assert conclude.label("de") == "Ergebnis wird zusammengeführt"
    assert events[-1].label("de") == "Abrechnung abgeschlossen"
    assert events[-1].label("fr") == "Billing settled"  # unknown language falls back to English


def test_reconnect_resumes_from_the_last_cursor() -> None:
    frames = story()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return sse(*frames[:4])  # the connection ends before a terminal event
        return sse(*frames[4:])

    client = _client(handler)
    events = _reconnecting_events(client)
    client.close()

    assert "last-event-id" not in requests[0].headers
    sent_cursors = [r.headers.get("last-event-id") for r in requests]
    assert sent_cursors == [None, frames[3]["event_cursor"]]
    assert [event.event_id for event in events] == [item["event_id"] for item in frames]


def test_trimmed_cursor_restart_from_head_delivers_each_event_once_and_the_terminal_above() -> None:
    frames = story()
    requests: list[httpx.Request] = []
    # After the reset the Backend replays what is still in the stream (same stream ids, so same event_ids)
    # and synthesizes the terminal and billing events (`reconciled-*`, cursor = last stream id read) above every
    # sequence sent so far. A second reset replays the same stream again and synthesizes the same ids again.
    last_stream_id = str(frames[5]["event_id"])
    above = int(str(frames[5]["sequence"])) + 1
    terminal = synthesized("terminal", sequence=above, last_stream_id=last_stream_id)
    billing = synthesized("billing", sequence=above + 1, last_stream_id=last_stream_id)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return sse(*frames[:6])
        if len(requests) == 2:
            return sse(*frames[3:6])  # first reset: only the replay, the connection drops again
        return sse(*frames[3:6], terminal, billing)  # second reset: replay and synthesized tail

    client = _client(handler)
    events = _reconnecting_events(client)
    client.close()

    assert [event.event_id for event in events] == [
        *(item["event_id"] for item in frames[:6]),
        "reconciled-completed",
        "reconciled-billing-settled",
    ]
    sequences = [event.sequence for event in events]
    assert sequences == sorted(set(sequences))
    assert events[-2].status == "completed"
    assert events[-1].is_billing_settled
    assert events[-1].event_cursor.startswith(f"v2.{last_stream_id}.")


def test_a_replayed_event_below_the_last_sequence_is_dropped_even_with_a_new_event_id() -> None:
    frames = story()
    requests: list[httpx.Request] = []
    old_sequence = int(str(frames[4]["sequence"]))
    old_sequence_new_id = frame(
        40, "running", "run.step.analyze", progress=(1, 2), sequence=old_sequence
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return sse(*frames[:6])
        return sse(old_sequence_new_id, *frames[6:])

    client = _client(handler)
    events = _reconnecting_events(client)
    client.close()

    assert old_sequence_new_id["event_id"] not in [event.event_id for event in events]
    assert [event.message_key for event in events][-3:] == [
        "run.step.conclude",
        "run.status.completed",
        "run.billing.settled",
    ]


def test_events_after_the_terminal_other_than_billing_are_not_delivered() -> None:
    frames = story()
    late_step = frame(30, "running", "run.step.analyze", progress=(2, 2))
    client = _client(lambda request: sse(*frames[:8], late_step, frames[8]))

    events = _events(client)
    client.close()

    assert [event.message_key for event in events][-2:] == [
        "run.status.completed",
        "run.billing.settled",
    ]
    assert late_step["event_id"] not in [event.event_id for event in events]


@pytest.mark.asyncio
async def test_async_events_arrive_typed_through_billing_settled() -> None:
    client = AsyncZentureClient(
        api_key=API_KEY,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(lambda request: sse(*story()))),
    )
    events = [
        event
        async for event in client.runs.iter_events(RUN_ID, timeout=10)
        if isinstance(event, PublicRunEvent)
    ]
    await client.aclose()

    assert [event.step for event in events if event.step == "analyze"] == ["analyze"] * 3
    assert events[-1].is_billing_settled
    assert events[4].label("de") == "Antwort wird geprüft (1/2)"


@pytest.mark.asyncio
async def test_async_trimmed_cursor_restart_delivers_each_event_once_then_ends() -> None:
    frames = story()
    requests: list[httpx.Request] = []
    last_stream_id = str(frames[5]["event_id"])
    above = int(str(frames[5]["sequence"])) + 1
    terminal = synthesized("terminal", sequence=above, last_stream_id=last_stream_id)
    billing = synthesized("billing", sequence=above + 1, last_stream_id=last_stream_id)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return sse(*frames[:6])
        if len(requests) == 2:
            return sse(*frames[3:6])
        return sse(*frames[3:6], terminal, billing)

    client = AsyncZentureClient(
        api_key=API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    listened = client.runs.iter_events(RUN_ID, timeout=120, initial_interval=0.0, max_interval=0.0)
    events = [event async for event in listened if isinstance(event, PublicRunEvent)]
    await client.aclose()

    assert [event.event_id for event in events] == [
        *(item["event_id"] for item in frames[:6]),
        "reconciled-completed",
        "reconciled-billing-settled",
    ]
    assert len(requests) == 3  # nothing is re-opened after billing.settled


def test_run_read_has_no_criteria_or_statements() -> None:
    from zenture._contract import PublicRunResponse

    run = PublicRunResponse.model_validate(
        {
            "run_id": RUN_ID,
            "status": "completed",
            "acceptance_decision": "revise",
            "criteria": [{"ref": "c", "status": "satisfied", "reason": "r", "hard_gate": True}],
            "statements": [
                {
                    "ref": "s",
                    "assessment": "supported",
                    "reason": "r",
                    "cited": True,
                    "start": 0,
                    "end": 1,
                }
            ],
        }
    )

    assert not hasattr(run, "criteria")
    assert not hasattr(run, "statements")
