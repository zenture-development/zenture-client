"""A scripted server that speaks the Backend's real Run wire (frames as its public models serialize them).

`POST /v1/runs` answers 202 with the queued Run; the event stream carries `run.event` frames whose `message_key`
is `run.status.<status>` / `run.step.<layer>` / `run.billing.settled`, a stream-id `event_id`, `progress_percent`
(comprehend 10, analyze 10 + 80 * share, conclude 95) and `progress {done,total}` only inside analyze steps; the
terminal frame carries `summary`; events the Backend synthesizes from the durable Run have the fixed id
`reconciled-<status>` / `reconciled-billing-settled` and the cursor of the last stream id read.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING
from uuid import UUID

import httpx

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

API_KEY = f"zt_live_{UUID(int=0).hex}"
RUN_ID = "run_33333333333343338333333333333333"
BASE_MS = 1_765_800_000_000
KEY = "start-2026-12-15-a"
Frame = dict[str, object]


def frame(
    n: int,
    status: str,
    message_key: str,
    *,
    progress: tuple[int, int] | None = None,
    ms: int | None = None,
    sequence: int | None = None,
) -> Frame:
    """One `run.event` as the Backend serializes it (stream id as event_id; absent progress is omitted)."""

    stream_id = f"{BASE_MS + (ms if ms is not None else n)}-0"
    event: Frame = {
        "type": "run.event",
        "event_id": stream_id,
        "run_id": RUN_ID,
        "sequence": sequence if sequence is not None else (BASE_MS + n) * 1000,
        "status": status,
        "message_key": message_key,
        "progress_percent": _percent(message_key, progress),
        "jobs_ahead": None,
        "estimated_start_seconds": None,
        "estimated_completion_seconds": None,
        "terminal_refs": [],
        "event_cursor": f"v2.{stream_id}.mac{n}",
    }
    if progress is not None:
        event["progress"] = {"done": progress[0], "total": progress[1]}
    if message_key == "run.status.completed":
        event["summary"] = {"run_id": RUN_ID, "status": "completed", "acceptance_decision": "ready"}
    return event


def _percent(message_key: str, progress: tuple[int, int] | None) -> int | None:
    if message_key == "run.step.comprehend":
        return 10
    if message_key == "run.step.conclude":
        return 95
    if message_key == "run.step.analyze" and progress is not None:
        done, total = progress
        return 10 + round((done / total if total else 0.0) * 80)
    return None


def synthesized(kind: str, *, sequence: int, last_stream_id: str) -> Frame:
    """A terminal (`kind="terminal"`) or billing event the Backend adds from the durable Run after a reset."""

    billing = kind == "billing"
    event: Frame = {
        "type": "run.event",
        "event_id": "reconciled-billing-settled" if billing else "reconciled-completed",
        "run_id": RUN_ID,
        "sequence": sequence,
        "status": "completed",
        "message_key": "run.billing.settled" if billing else "run.status.completed",
        "progress_percent": None,
        "jobs_ahead": None,
        "estimated_start_seconds": None,
        "estimated_completion_seconds": None,
        "terminal_refs": [],
        "event_cursor": f"v2.{last_stream_id}.macsynth",
    }
    if not billing:
        event["summary"] = {"run_id": RUN_ID, "status": "completed", "acceptance_decision": "ready"}
    return event


def heartbeat(n: int) -> Frame:
    return {
        "type": "run.heartbeat",
        "event_id": f"hb-{n}",
        "run_id": RUN_ID,
        "sequence": (BASE_MS + n) * 1000,
    }


def _record(item: Frame) -> bytes:
    kind = "run.heartbeat" if item["type"] == "run.heartbeat" else "run.event"
    data = json.dumps(item, sort_keys=True, separators=(",", ":"))
    return f"id: {item['event_id']}\nevent: {kind}\ndata: {data}\n\n".encode()


def sse(*frames: Frame) -> httpx.Response:
    """A stream that delivers the frames and then closes cleanly."""

    body = b"".join(_record(item) for item in frames)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)


class _Stream(httpx.SyncByteStream, httpx.AsyncByteStream):
    """Frames first, then an `after` source of chunks (one per `pause`); usable by sync and async clients."""

    def __init__(self, frames: list[Frame], *, after: Iterator[bytes] | None, pause: float) -> None:
        self._frames = frames
        self._after = after
        self._pause = pause

    def __iter__(self) -> Iterator[bytes]:
        for item in self._frames:
            yield _record(item)
        if self._after is not None:
            for chunk in self._after:
                time.sleep(self._pause)
                yield chunk

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for item in self._frames:
            yield _record(item)
        if self._after is not None:
            for chunk in self._after:
                await asyncio.sleep(self._pause)
                yield chunk


def endless_heartbeats(*frames: Frame, pause: float = 0.01) -> httpx.Response:
    """The frames, then heartbeats forever (a stream that never closes and never settles billing)."""

    def beats() -> Iterator[bytes]:
        n = 100
        while True:
            n += 1
            yield _record(heartbeat(n))

    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        stream=_Stream(list(frames), after=beats(), pause=pause),
    )


def failing_after(*frames: Frame, error: Exception) -> httpx.Response:
    """The frames, then the connection fails with `error`."""

    def broken() -> Iterator[bytes]:
        raise error
        yield b""  # pragma: no cover -- makes this a generator

    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        stream=_Stream(list(frames), after=broken(), pause=0.0),
    )


def story() -> list[Frame]:
    """queued -> running -> comprehend -> 3 analyze -> conclude -> completed -> billing.settled."""

    return [
        frame(1, "queued", "run.status.queued"),
        frame(2, "running", "run.status.running"),
        frame(3, "running", "run.step.comprehend"),
        frame(4, "running", "run.step.analyze", progress=(0, 2)),
        frame(5, "running", "run.step.analyze", progress=(1, 2)),
        frame(6, "running", "run.step.analyze", progress=(2, 2)),
        frame(7, "running", "run.step.conclude"),
        frame(8, "completed", "run.status.completed"),
        frame(9, "completed", "run.billing.settled"),
    ]


def queued_run() -> Frame:
    return {"run_id": RUN_ID, "status": "queued", "next_action": "wait_for_run", "eta_seconds": 30}


def saturation_503() -> httpx.Response:
    """The full-queue answer: Retry-After 30 and explicit nulls where the Backend sends null."""

    return httpx.Response(
        503,
        headers={"Retry-After": "30"},
        json={
            "error": {
                "code": "capacity_temporarily_unavailable",
                "message": "Public Run request failed.",
                "issues": [],
                "retryable": True,
                "retry_after_seconds": 30,
                "reason": None,
                "next_action": None,
            },
            "request_id": "req_00000000000000000000000000000000",
        },
    )
