"""Run status streaming of the new Run core: typed step and progress, unknown events, run.error."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from uuid import UUID

import httpx
import pytest

from zenture import AsyncZentureClient, ZentureClient
from zenture.errors import ZentureAPIError
from zenture.types import PublicRunEvent

if TYPE_CHECKING:
    from collections.abc import Callable

    from zenture.types import PublicRunStreamMessage

API_KEY = f"zt_live_{UUID(int=0).hex}"
RUN_ID = "run_33333333333343338333333333333333"
RUN_PATH = f"/v1/runs/{RUN_ID}"
STREAM_PATH = f"{RUN_PATH}/events/stream"


def _frame(payload: dict[str, object]) -> bytes:
    return f"event: {payload['type']}\ndata: {json.dumps(payload)}\n\n".encode()


def _event(
    n: int,
    status: str,
    message_key: str,
    *,
    percent: int | None = None,
    progress: tuple[int, int] | None = None,
) -> bytes:
    payload: dict[str, object] = {
        "type": "run.event",
        "event_id": f"17680000000{n:02d}-0",
        "run_id": RUN_ID,
        "sequence": 1768000000000 + n,
        "status": status,
        "message_key": message_key,
        "event_cursor": f"cursor_{n:03d}",
    }
    if percent is not None:
        payload["progress_percent"] = percent
    if progress is not None:
        payload["progress"] = {"done": progress[0], "total": progress[1]}
    return _frame(payload)


def _error(n: int, *, retryable: bool, terminal: bool) -> bytes:
    return _frame(
        {
            "type": "run.error",
            "event_id": f"error_{n:03d}",
            "run_id": RUN_ID,
            "sequence": 1768000000000 + n,
            "code": "dependency_unavailable",
            "message": "the Run could not be followed",
            "retryable": retryable,
            "terminal": terminal,
        }
    )


def _unknown(n: int) -> bytes:
    return _frame(
        {
            "type": "run.future_kind",
            "event_id": f"future_{n:03d}",
            "run_id": RUN_ID,
            "sequence": 1768000000000 + n,
            "detail": {"anything": True},
        }
    )


QUEUED = _event(1, "queued", "run.status.queued")
COMPREHEND = _event(2, "running", "run.step.comprehend", percent=10)
ANALYZE_1 = _event(3, "running", "run.step.analyze", percent=37, progress=(1, 3))
ANALYZE_2 = _event(4, "running", "run.step.analyze", percent=63, progress=(2, 3))
ANALYZE_3 = _event(5, "running", "run.step.analyze", percent=90, progress=(3, 3))
CONCLUDE = _event(6, "running", "run.step.conclude", percent=95)
COMPLETED = _event(7, "completed", "run.status.completed")
SETTLED = _event(8, "completed", "run.billing.settled")

FULL_SEQUENCE = (QUEUED, COMPREHEND, ANALYZE_1, ANALYZE_2, ANALYZE_3, CONCLUDE, COMPLETED, SETTLED)


def _sse(*parts: bytes) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-type": "text/event-stream"}, content=b"".join(parts)
    )


def _handler(
    *streams: httpx.Response,
) -> tuple[Callable[[httpx.Request], httpx.Response], list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == STREAM_PATH
        requests.append(request)
        return streams[min(len(streams) - 1, len(requests) - 1)]

    return handler, requests


def _sync(handler: Callable[[httpx.Request], httpx.Response]) -> ZentureClient:
    return ZentureClient(
        api_key=API_KEY, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def _async(handler: Callable[[httpx.Request], httpx.Response]) -> AsyncZentureClient:
    return AsyncZentureClient(
        api_key=API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def _events(messages: list[PublicRunStreamMessage]) -> list[PublicRunEvent]:
    return [m for m in messages if isinstance(m, PublicRunEvent)]


def _keys(messages: list[PublicRunStreamMessage]) -> list[str]:
    return [m.message_key for m in _events(messages)]


def _summary(
    messages: list[PublicRunStreamMessage],
) -> list[tuple[str, str | None, int | None, tuple[int, int] | None]]:
    return [
        (
            m.message_key,
            m.step,
            m.progress_percent,
            None if m.progress is None else (m.progress.done, m.progress.total),
        )
        for m in _events(messages)
    ]


EXPECTED_VISIBLE = [
    ("run.status.queued", None, None, None),
    ("run.step.comprehend", "comprehend", 10, None),
    ("run.step.analyze", "analyze", 37, (1, 3)),
    ("run.step.analyze", "analyze", 63, (2, 3)),
    ("run.step.analyze", "analyze", 90, (3, 3)),
    ("run.step.conclude", "conclude", 95, None),
    ("run.status.completed", None, None, None),
]


def test_sync_iter_events_follows_the_full_new_core_sequence() -> None:
    handler, requests = _handler(_sse(*FULL_SEQUENCE))
    client = _sync(handler)

    messages = list(client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0))

    assert _summary(messages) == EXPECTED_VISIBLE
    assert all(isinstance(m, PublicRunEvent) for m in messages)
    assert len(requests) == 1
    client.close()


@pytest.mark.asyncio
async def test_async_iter_events_follows_the_full_new_core_sequence() -> None:
    handler, _ = _handler(_sse(*FULL_SEQUENCE))
    client = _async(handler)

    messages = [
        m async for m in client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0)
    ]

    assert _summary(messages) == EXPECTED_VISIBLE
    await client.aclose()


def test_sync_billing_settled_event_parses_as_the_server_sends_it() -> None:
    handler, _ = _handler(_sse(SETTLED))
    client = _sync(handler)

    (message,) = client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0)

    assert isinstance(message, PublicRunEvent)
    assert (message.status, message.message_key, message.step, message.progress) == (
        "completed",
        "run.billing.settled",
        None,
        None,
    )
    client.close()


def test_sync_iter_events_skips_an_unknown_event_type_in_the_middle() -> None:
    handler, requests = _handler(_sse(QUEUED, COMPREHEND, _unknown(20), ANALYZE_1, COMPLETED))
    client = _sync(handler)

    messages = list(client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0))

    assert _keys(messages) == [
        "run.status.queued",
        "run.step.comprehend",
        "run.step.analyze",
        "run.status.completed",
    ]
    assert len(requests) == 1
    client.close()


@pytest.mark.asyncio
async def test_async_iter_events_skips_an_unknown_event_type_in_the_middle() -> None:
    handler, _ = _handler(_sse(QUEUED, _unknown(20), COMPLETED))
    client = _async(handler)

    messages = [
        m async for m in client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0)
    ]

    assert _keys(messages) == ["run.status.queued", "run.status.completed"]
    await client.aclose()


def test_sync_wait_keeps_the_stream_through_an_unknown_event_type() -> None:
    reads: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == STREAM_PATH:
            reads.append("stream")
            return _sse(QUEUED, _unknown(20), COMPLETED)
        reads.append("get")
        status = "completed" if reads.count("get") > 1 else "queued"
        return httpx.Response(
            200,
            json={
                "run_id": RUN_ID,
                "generation": 1,
                "family": "knowledge",
                "work_type": "answer",
                "input_kind": "text",
                "profile": "standard",
                "status": status,
                "created_at": "2026-08-30T12:00:00Z",
                "updated_at": "2026-08-30T12:00:00Z",
                "queue": {"queue_reason": "queue:admitted", "jobs_ahead": 0},
                "cancellation_requested": False,
            },
        )

    client = _sync(handler)

    result = client.runs.wait(RUN_ID, timeout=30.0, initial_interval=8.0, max_interval=8.0)

    assert result.status.value == "completed"
    assert reads == ["get", "stream", "get"]
    client.close()


def _drain(client: ZentureClient, seen: list[PublicRunStreamMessage]) -> None:
    for message in client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0):
        seen.append(message)


@pytest.mark.parametrize("terminal", [True, False])
def test_sync_iter_events_raises_a_typed_error_on_a_non_retryable_run_error(
    terminal: bool,
) -> None:
    handler, requests = _handler(
        _sse(QUEUED, ANALYZE_1, _error(30, retryable=False, terminal=terminal))
    )
    client = _sync(handler)
    seen: list[PublicRunStreamMessage] = []

    with pytest.raises(ZentureAPIError) as caught:
        _drain(client, seen)

    assert caught.value.error_code == "dependency_unavailable"
    assert caught.value.retryable is False
    assert [m.event_id for m in seen] == [
        "1768000000001-0",
        "1768000000003-0",
        "error_030",
    ]
    assert len(requests) == 1
    client.close()


@pytest.mark.asyncio
async def test_async_iter_events_raises_a_typed_error_on_a_non_retryable_run_error() -> None:
    handler, _ = _handler(_sse(QUEUED, _error(30, retryable=False, terminal=True)))
    client = _async(handler)

    with pytest.raises(ZentureAPIError) as caught:
        async for _ in client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0):
            pass

    assert caught.value.error_code == "dependency_unavailable"
    await client.aclose()


def test_sync_iter_events_reconnect_resumes_progress_from_the_cursor() -> None:
    handler, requests = _handler(
        _sse(QUEUED, COMPREHEND, ANALYZE_1, _error(30, retryable=True, terminal=False)),
        _sse(ANALYZE_2, ANALYZE_3, CONCLUDE, COMPLETED),
    )
    client = _sync(handler)

    messages = list(client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0))

    assert _summary(messages) == EXPECTED_VISIBLE
    assert requests[1].headers["last-event-id"] == "cursor_003"
    client.close()


@pytest.mark.asyncio
async def test_async_iter_events_reconnect_resumes_progress_from_the_cursor() -> None:
    handler, requests = _handler(
        _sse(QUEUED, COMPREHEND, ANALYZE_1, _error(30, retryable=True, terminal=False)),
        _sse(ANALYZE_2, ANALYZE_3, CONCLUDE, COMPLETED),
    )
    client = _async(handler)

    messages = [
        m async for m in client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0)
    ]

    assert _summary(messages) == EXPECTED_VISIBLE
    assert requests[1].headers["last-event-id"] == "cursor_003"
    await client.aclose()


def test_sync_skipped_unknown_event_leaves_the_reconnect_cursor_at_the_last_known_event() -> None:
    handler, requests = _handler(
        _sse(QUEUED, ANALYZE_1, _unknown(9), _error(30, retryable=True, terminal=False)),
        _sse(ANALYZE_2, ANALYZE_3, CONCLUDE, COMPLETED),
    )
    client = _sync(handler)

    messages = list(client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0))

    assert requests[1].headers["last-event-id"] == "cursor_003"
    assert "run.future_kind" not in _keys(messages)
    client.close()


def test_sync_non_retryable_run_error_after_a_retryable_one_with_the_same_id_raises() -> None:
    handler, requests = _handler(
        _sse(QUEUED, _error(30, retryable=True, terminal=False)),
        _sse(_error(30, retryable=False, terminal=True)),
    )
    client = _sync(handler)

    with pytest.raises(ZentureAPIError) as caught:
        list(client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0))

    assert caught.value.error_code == "dependency_unavailable"
    assert len(requests) == 2
    client.close()


@pytest.mark.asyncio
async def test_async_non_retryable_run_error_after_a_retryable_with_the_same_id_raises() -> None:
    handler, requests = _handler(
        _sse(QUEUED, _error(30, retryable=True, terminal=False)),
        _sse(_error(30, retryable=False, terminal=True)),
    )
    client = _async(handler)

    with pytest.raises(ZentureAPIError) as caught:
        async for _ in client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0):
            pass

    assert caught.value.error_code == "dependency_unavailable"
    assert len(requests) == 2
    await client.aclose()


def test_in_stream_error_str_names_a_stream_error_not_an_http_status() -> None:
    handler, _ = _handler(_sse(_error(30, retryable=False, terminal=True)))
    client = _sync(handler)

    with pytest.raises(ZentureAPIError) as caught:
        list(client.runs.iter_events(RUN_ID, initial_interval=0.0, max_interval=0.0))

    assert caught.value.status_code == 200
    assert str(caught.value) == "stream error dependency_unavailable: the Run could not be followed"
    client.close()


@pytest.mark.parametrize(
    ("status", "key", "extra", "step", "jobs_ahead"),
    [
        ("failed", "run.status.failed", {}, None, None),
        ("cancelled", "run.status.cancelled", {}, None, None),
        ("degraded", "run.status.degraded", {}, None, None),
        ("queued", "run.status.queued", {"jobs_ahead": 3}, None, 3),
        ("running", "run.step.future_layer", {}, None, None),
    ],
)
def test_run_event_parses_other_statuses_and_an_unknown_step_layer(
    status: str, key: str, extra: dict[str, object], step: str | None, jobs_ahead: int | None
) -> None:
    event = PublicRunEvent.model_validate(
        {
            "type": "run.event",
            "event_id": "1768000000001-0",
            "run_id": RUN_ID,
            "sequence": 1768000000001,
            "status": status,
            "message_key": key,
            "event_cursor": "cursor_001",
            **extra,
        }
    )

    assert (event.status, event.step, event.jobs_ahead) == (status, step, jobs_ahead)
