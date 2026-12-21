"""Single-call tests for the public Run convenience helper: one POST /runs, no prepare step."""

from __future__ import annotations

import asyncio
import json
from uuid import UUID

import httpx
import pytest

from zenture import AsyncZentureClient, ZentureClient
from zenture.errors import ZentureIdempotencyConflictError

# Deterministic synthetic fixture for MockTransport-only tests; no real credentials/network.
API_KEY = f"zt_live_{UUID(int=0).hex}"
RUN_ID = "run_33333333333343338333333333333333"


def _run() -> dict[str, object]:
    return {
        "run_id": RUN_ID,
        "generation": 1,
        "family": "knowledge",
        "work_type": "answer",
        "input_kind": "text",
        "profile": "standard",
        "status": "queued",
        "created_at": "2026-09-10T12:00:00Z",
        "updated_at": "2026-09-10T12:00:00Z",
        "queue": {"queue_reason": "queue:admitted", "jobs_ahead": 0},
        "cancellation_requested": False,
    }


def _rejection() -> dict[str, object]:
    return {
        "error": {
            "code": "idempotency_conflict",
            "message": "The key was used with a different request.",
        },
        "request_id": "req_00000000000000000000000000000000",
    }


def _assert_start_request(request: httpx.Request) -> None:
    assert request.method == "POST"
    assert request.url.path == "/v1/runs"
    assert json.loads(request.content) == {
        "task": "Review this answer.",
        "artifact": {"type": "text", "value": "Selected answer"},
        "profile": "standard",
    }
    assert request.headers["idempotency-key"] == "run-parity"
    assert request.headers["prefer"] == "wait=15"


def test_sync_run_is_one_post_with_one_idempotency_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        _assert_start_request(request)
        return httpx.Response(202, json=_run())

    client = ZentureClient(
        api_key=API_KEY,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )
    try:
        result = client.runs.run(
            task="Review this answer.",
            artifact={"type": "text", "value": "Selected answer"},
            idempotency_key="run-parity",
            wait=15,
        )
    finally:
        client.close()

    assert result.run_id == RUN_ID
    assert [request.url.path for request in seen] == ["/v1/runs"]


def test_sync_run_forwards_server_rejection_as_typed_api_error() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        _assert_start_request(request)
        return httpx.Response(409, json=_rejection())

    client = ZentureClient(
        api_key=API_KEY,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )
    try:
        with pytest.raises(ZentureIdempotencyConflictError) as exc_info:
            client.runs.run(
                task="Review this answer.",
                artifact={"type": "text", "value": "Selected answer"},
                idempotency_key="run-parity",
                wait=15,
            )
    finally:
        client.close()

    assert type(exc_info.value) is ZentureIdempotencyConflictError
    assert exc_info.value.error_code == "idempotency_conflict"
    assert exc_info.value.status_code == 409
    assert [request.url.path for request in seen] == ["/v1/runs"]


def test_async_run_is_one_post_with_one_idempotency_key() -> None:
    async def exercise() -> None:
        seen: list[httpx.Request] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            _assert_start_request(request)
            return httpx.Response(202, json=_run())

        client = AsyncZentureClient(
            api_key=API_KEY,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            max_retries=0,
        )
        try:
            result = await client.runs.run(
                task="Review this answer.",
                artifact={"type": "text", "value": "Selected answer"},
                idempotency_key="run-parity",
                wait=15,
            )
        finally:
            await client.aclose()

        assert result.run_id == RUN_ID
        assert [request.url.path for request in seen] == ["/v1/runs"]

    asyncio.run(exercise())


def test_async_run_forwards_server_rejection_as_typed_api_error() -> None:
    async def exercise() -> None:
        seen: list[httpx.Request] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            _assert_start_request(request)
            return httpx.Response(409, json=_rejection())

        client = AsyncZentureClient(
            api_key=API_KEY,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            max_retries=0,
        )
        try:
            with pytest.raises(ZentureIdempotencyConflictError) as exc_info:
                await client.runs.run(
                    task="Review this answer.",
                    artifact={"type": "text", "value": "Selected answer"},
                    idempotency_key="run-parity",
                    wait=15,
                )
        finally:
            await client.aclose()

        assert type(exc_info.value) is ZentureIdempotencyConflictError
        assert exc_info.value.error_code == "idempotency_conflict"
        assert exc_info.value.status_code == 409
        assert [request.url.path for request in seen] == ["/v1/runs"]

    asyncio.run(exercise())
