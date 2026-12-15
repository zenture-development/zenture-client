"""What iter_events does after the terminal event: wait for billing.settled, but only for a bounded time."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import httpx
import pytest
from _run_wire import (
    API_KEY,
    RUN_ID,
    endless_heartbeats,
    failing_after,
    frame,
    heartbeat,
    sse,
    story,
    synthesized,
)

from zenture import AsyncZentureClient, ZentureClient
from zenture._contract import PublicRunEvent
from zenture.errors import ZentureTransportError

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

TERMINAL_AT = 8  # story()[:8] ends with the terminal event; story()[8] is billing.settled
_GRACE = "_POST_TERMINAL_GRACE"


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> ZentureClient:
    return ZentureClient(
        api_key=API_KEY, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )


def _async_client(handler: Callable[[httpx.Request], httpx.Response]) -> AsyncZentureClient:
    return AsyncZentureClient(
        api_key=API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def _keys(events: Sequence[object]) -> list[str]:
    return [e.message_key for e in events if isinstance(e, PublicRunEvent)]


def _terminal_delivered(delivered: list[object]) -> bool:
    return _keys(delivered)[-1:] == ["run.status.completed"]


def test_a_stream_closing_after_the_terminal_without_billing_ends_without_reconnecting() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return sse(*story()[:TERMINAL_AT])

    client = _client(handler)
    events = list(client.runs.iter_events(RUN_ID, timeout=60, initial_interval=0.0))
    client.close()

    assert _keys(events)[-1] == "run.status.completed"
    assert len(requests) == 1


@pytest.mark.parametrize("with_stop", [False, True])
def test_billing_after_a_heartbeat_is_delivered_with_or_without_a_stop_predicate(
    with_stop: bool,
) -> None:
    frames = story()
    client = _client(lambda request: sse(*frames[:TERMINAL_AT], heartbeat(1), frames[8]))

    events = list(
        client.runs.iter_events(RUN_ID, timeout=10, stop=(lambda: False) if with_stop else None)
    )
    client.close()

    assert _keys(events)[-2:] == ["run.status.completed", "run.billing.settled"]


def test_the_stop_predicate_ends_the_wait_after_the_terminal_cleanly() -> None:
    delivered: list[object] = []
    client = _client(lambda request: endless_heartbeats(*story()[:TERMINAL_AT]))

    for event in client.runs.iter_events(RUN_ID, stop=lambda: _terminal_delivered(delivered)):
        delivered.append(event)
    client.close()

    assert _keys(delivered)[-1] == "run.status.completed"


def test_a_silent_billing_ends_at_the_grace_window(monkeypatch: pytest.MonkeyPatch) -> None:
    import zenture._resources.runs as runs

    monkeypatch.setattr(runs, _GRACE, 0.2)
    client = _client(lambda request: endless_heartbeats(*story()[:TERMINAL_AT]))

    started = time.monotonic()
    events = list(client.runs.iter_events(RUN_ID))  # no timeout, no stop
    client.close()

    assert _keys(events)[-1] == "run.status.completed"
    assert time.monotonic() - started < 5


def test_the_timeout_clamps_the_wait_after_the_terminal_and_ends_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import zenture._resources.runs as runs

    # A 0.3 s listen would otherwise re-open its connection for the final window before the terminal event.
    monkeypatch.setattr(runs, "_SYNC_STREAM_HEARTBEAT_INTERVAL", 0.01)
    client = _client(lambda request: endless_heartbeats(*story()[:TERMINAL_AT]))

    started = time.monotonic()
    # the grace window is 60 s, the timeout is shorter
    events = list(client.runs.iter_events(RUN_ID, timeout=0.3))
    client.close()

    assert _keys(events)[-1] == "run.status.completed"
    assert time.monotonic() - started < 5


def test_a_transport_error_after_the_terminal_is_raised_not_swallowed() -> None:
    client = _client(
        lambda request: failing_after(
            *story()[:TERMINAL_AT], error=httpx.ReadError("connection lost")
        )
    )

    with pytest.raises(ZentureTransportError):
        list(client.runs.iter_events(RUN_ID, timeout=10))
    client.close()


def test_silence_after_the_terminal_reconnects_within_the_grace_and_delivers_billing() -> None:
    frames = story()
    requests: list[httpx.Request] = []
    billing = synthesized(
        "billing", sequence=int(str(frames[7]["sequence"])) + 1, last_stream_id="1-0"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return failing_after(*frames[:TERMINAL_AT], error=httpx.ReadTimeout("silent"))
        return sse(billing)

    client = _client(handler)
    events = list(client.runs.iter_events(RUN_ID, timeout=60))
    client.close()

    assert _keys(events)[-2:] == ["run.status.completed", "run.billing.settled"]
    assert requests[1].headers["last-event-id"] == frames[7]["event_cursor"]


def test_endless_silence_after_the_terminal_ends_at_the_grace_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import zenture._resources.runs as runs

    monkeypatch.setattr(runs, _GRACE, 0.2)
    frames = story()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return failing_after(*frames[:TERMINAL_AT], error=httpx.ReadTimeout("silent"))
        return failing_after(error=httpx.ReadTimeout("silent"))

    client = _client(handler)
    events = list(client.runs.iter_events(RUN_ID, timeout=60, initial_interval=0.0))
    client.close()

    assert _keys(events)[-1] == "run.status.completed"
    assert len(requests) >= 2


@pytest.mark.asyncio
async def test_async_a_stream_that_closes_after_the_terminal_ends_without_reconnecting() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return sse(*story()[:TERMINAL_AT])

    client = _async_client(handler)
    events = [e async for e in client.runs.iter_events(RUN_ID, timeout=60, initial_interval=0.0)]
    await client.aclose()

    assert _keys(events)[-1] == "run.status.completed"
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("with_stop", [False, True])
async def test_async_billing_after_a_heartbeat_is_delivered_with_or_without_stop(
    with_stop: bool,
) -> None:
    frames = story()
    client = _async_client(lambda request: sse(*frames[:TERMINAL_AT], heartbeat(1), frames[8]))

    events = [
        e
        async for e in client.runs.iter_events(
            RUN_ID, timeout=10, stop=(lambda: False) if with_stop else None
        )
    ]
    await client.aclose()

    assert _keys(events)[-2:] == ["run.status.completed", "run.billing.settled"]


@pytest.mark.asyncio
async def test_async_the_stop_predicate_ends_the_wait_after_the_terminal_cleanly() -> None:
    delivered: list[object] = []
    client = _async_client(lambda request: endless_heartbeats(*story()[:TERMINAL_AT]))

    async for event in client.runs.iter_events(RUN_ID, stop=lambda: _terminal_delivered(delivered)):
        delivered.append(event)
    await client.aclose()

    assert _keys(delivered)[-1] == "run.status.completed"


@pytest.mark.asyncio
async def test_async_a_silent_billing_ends_at_the_grace_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import zenture._resources.runs as runs

    monkeypatch.setattr(runs, _GRACE, 0.2)
    client = _async_client(lambda request: endless_heartbeats(*story()[:TERMINAL_AT]))

    started = time.monotonic()
    events = [e async for e in client.runs.iter_events(RUN_ID)]
    await client.aclose()

    assert _keys(events)[-1] == "run.status.completed"
    assert time.monotonic() - started < 5


@pytest.mark.asyncio
async def test_async_the_timeout_clamps_the_wait_after_the_terminal_and_ends_cleanly() -> None:
    client = _async_client(lambda request: endless_heartbeats(*story()[:TERMINAL_AT]))

    started = time.monotonic()
    events = [e async for e in client.runs.iter_events(RUN_ID, timeout=0.3)]
    await client.aclose()

    assert _keys(events)[-1] == "run.status.completed"
    assert time.monotonic() - started < 5


@pytest.mark.asyncio
async def test_async_a_transport_error_after_the_terminal_is_raised_not_swallowed() -> None:
    client = _async_client(
        lambda request: failing_after(
            *story()[:TERMINAL_AT], error=httpx.ReadError("connection lost")
        )
    )

    with pytest.raises(ZentureTransportError):
        async for _ in client.runs.iter_events(RUN_ID, timeout=10):
            pass
    await client.aclose()


def test_the_terminal_summary_frame_is_accepted() -> None:
    terminal = frame(8, "completed", "run.status.completed")
    assert "summary" in terminal
    client = _client(lambda request: sse(terminal))
    events = list(client.runs.iter_events(RUN_ID, timeout=10))
    client.close()

    assert _keys(events) == ["run.status.completed"]
