"""The SDK on the queue-first Run lifecycle, against a scripted server that speaks the Backend's wire.

The frames follow the Backend's public models: `POST /v1/runs` answers 202 with the queued Run, the event stream
carries `run.event` frames whose `message_key` is `run.status.<status>` / `run.step.<layer>` / `run.billing.settled`,
`progress {done,total}` only inside analyze steps, a stream-id `event_id`, and a sequence derived from the stream.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from uuid import UUID

import httpx
import pytest

from zenture import AsyncZentureClient, ZentureClient
from zenture._contract import PublicRunEvent
from zenture.errors import ZentureAPIError

if TYPE_CHECKING:
    from collections.abc import Callable

API_KEY = f"zt_live_{UUID(int=0).hex}"
RUN_ID = "run_33333333333343338333333333333333"
STREAM_PATH = f"/v1/runs/{RUN_ID}/events/stream"
BASE_MS = 1_765_800_000_000
KEY = "start-2026-12-15-a"


def _frame(
    n: int,
    status: str,
    message_key: str,
    *,
    progress: tuple[int, int] | None = None,
    ms: int | None = None,
    sequence: int | None = None,
) -> dict[str, object]:
    """One `run.event` as the Backend serializes it (stream id as event_id; absent progress is omitted)."""

    stream_id = f"{BASE_MS + (ms if ms is not None else n)}-0"
    frame: dict[str, object] = {
        "type": "run.event",
        "event_id": stream_id,
        "run_id": RUN_ID,
        "sequence": sequence if sequence is not None else (BASE_MS + n) * 1000,
        "status": status,
        "message_key": message_key,
        "progress_percent": None,
        "jobs_ahead": None,
        "estimated_start_seconds": None,
        "estimated_completion_seconds": None,
        "terminal_refs": [],
        "event_cursor": f"v2.{stream_id}.mac{n}",
    }
    if progress is not None:
        frame["progress"] = {"done": progress[0], "total": progress[1]}
    return frame


def _sse(*frames: dict[str, object]) -> httpx.Response:
    body = "".join(
        f"id: {frame['event_id']}\nevent: run.event\ndata: "
        f"{json.dumps(frame, sort_keys=True, separators=(',', ':'))}\n\n"
        for frame in frames
    )
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())


def _story() -> list[dict[str, object]]:
    return [
        _frame(1, "queued", "run.status.queued"),
        _frame(2, "running", "run.status.running"),
        _frame(3, "running", "run.step.comprehend"),
        _frame(4, "running", "run.step.analyze", progress=(0, 2)),
        _frame(5, "running", "run.step.analyze", progress=(1, 2)),
        _frame(6, "running", "run.step.analyze", progress=(2, 2)),
        _frame(7, "running", "run.step.conclude"),
        _frame(8, "completed", "run.status.completed"),
        _frame(9, "completed", "run.billing.settled"),
    ]


def _queued_run() -> dict[str, object]:
    return {"run_id": RUN_ID, "status": "queued", "next_action": "wait_for_run", "eta_seconds": 30}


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
        return httpx.Response(202, json=_queued_run())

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
        return httpx.Response(202, json=_queued_run())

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


def test_full_queue_503_is_retried_with_the_same_key_after_retry_after(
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
            return httpx.Response(
                503,
                headers={"Retry-After": "5"},
                json={
                    "error": {
                        "code": "capacity_temporarily_unavailable",
                        "message": "Public Run request failed.",
                        "retryable": True,
                        "retry_after_seconds": 5,
                        "reason": "global_saturation",
                    },
                    "request_id": "req_00000000000000000000000000000000",
                },
            )
        return httpx.Response(202, json=_queued_run())

    client = _client(handler, max_retries=1)
    run = client.runs.run(
        task="Review this answer.",
        artifact={"type": "text", "value": "Selected answer"},
        idempotency_key=KEY,
    )
    client.close()

    assert run.status.value == "queued"
    assert keys == [KEY, KEY]
    assert sleeps == [5.0]


def test_full_queue_503_surfaces_the_retry_hint_when_not_retried() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            headers={"Retry-After": "5"},
            json={
                "error": {
                    "code": "capacity_temporarily_unavailable",
                    "message": "Public Run request failed.",
                    "retryable": True,
                    "retry_after_seconds": 5,
                    "reason": "global_saturation",
                },
                "request_id": "req_00000000000000000000000000000000",
            },
        )

    client = _client(handler, max_retries=0)
    with pytest.raises(ZentureAPIError) as raised:
        client.runs.run(
            task="Review this answer.",
            artifact={"type": "text", "value": "Selected answer"},
            idempotency_key=KEY,
        )
    client.close()

    assert raised.value.status_code == 503
    assert raised.value.retry_after == 5.0
    assert raised.value.retry_after_seconds == 5
    assert raised.value.reason == "global_saturation"
    assert raised.value.retryable is True


def test_events_arrive_typed_from_queued_to_billing_settled() -> None:
    client = _client(lambda request: _sse(*_story()))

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
    sequences = [event.sequence for event in events]
    assert sequences == sorted(set(sequences))
    assert events[-1].is_billing_settled
    assert not events[-2].is_billing_settled


def test_step_labels_follow_the_language() -> None:
    client = _client(lambda request: _sse(*_story()))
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
    story = _story()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return _sse(*story[:4])  # the connection ends before a terminal event
        return _sse(*story[4:])

    client = _client(handler)
    events = _reconnecting_events(client)
    client.close()

    assert "last-event-id" not in requests[0].headers
    sent_cursors = [r.headers.get("last-event-id") for r in requests]
    assert sent_cursors == [None, story[3]["event_cursor"]]
    assert [event.event_id for event in events] == [frame["event_id"] for frame in story]


def test_trimmed_cursor_restart_from_head_delivers_each_event_once_and_the_terminal_above() -> None:
    story = _story()
    requests: list[httpx.Request] = []
    # After the reset the Backend replays what is still in the stream (same stream ids, so same event_ids)
    # and synthesizes the terminal and billing events above every sequence sent on the first connection.
    synthesized_terminal = _frame(
        20, "completed", "run.status.completed", ms=900, sequence=(BASE_MS + 900) * 1000
    )
    synthesized_billing = _frame(
        21, "completed", "run.billing.settled", ms=901, sequence=(BASE_MS + 901) * 1000
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return _sse(*story[:6])
        return _sse(*story[3:6], synthesized_terminal, synthesized_billing)

    client = _client(handler)
    events = _reconnecting_events(client)
    client.close()

    assert [event.event_id for event in events] == [
        *(frame["event_id"] for frame in story[:6]),
        synthesized_terminal["event_id"],
        synthesized_billing["event_id"],
    ]
    sequences = [event.sequence for event in events]
    assert sequences == sorted(set(sequences))
    assert events[-2].status == "completed"
    assert events[-1].is_billing_settled


def test_a_replayed_event_below_the_last_sequence_is_dropped_even_with_a_new_event_id() -> None:
    story = _story()
    requests: list[httpx.Request] = []
    old_sequence = int(str(story[4]["sequence"]))
    old_sequence_new_id = _frame(
        40, "running", "run.step.analyze", progress=(1, 2), sequence=old_sequence
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return _sse(*story[:6])
        return _sse(old_sequence_new_id, *story[6:])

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
    story = _story()
    late_step = _frame(30, "running", "run.step.analyze", progress=(2, 2))
    client = _client(lambda request: _sse(*story[:8], late_step, story[8]))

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
        http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: _sse(*_story()))
        ),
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
