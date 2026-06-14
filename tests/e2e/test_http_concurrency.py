"""HTTP-level concurrency acceptance test.

This starts a real Uvicorn/FastAPI server and sends overlapping HTTP requests
through the public API into PostgreSQL. It is a correctness check for
no-oversell behavior, not a browser test and not a throughput benchmark.
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from ticketmajor.db.models import ReservationRecord
from ticketmajor.db.session import create_session_factory
from tests.e2e.db_cleanup import cleanup_events

pytestmark = [pytest.mark.e2e, pytest.mark.concurrency]

if os.environ.get("RUN_HTTP_CONCURRENCY_E2E") != "1":
    pytestmark.append(
        pytest.mark.skip(reason="run with make test-e2e-concurrency")
    )

EVENT_CAPACITY = 5
CONCURRENT_ATTEMPTS = 100
BASE_PRICE_CENTS = 10_000
SOLD_OUT_DETAIL = "no ticket is currently available to reserve"
HTTP_CONCURRENCY_EVENT_PREFIX = "http-concurrency-"


@dataclass(frozen=True)
class WorkerResult:
    kind: str
    detail: str = ""


@pytest.fixture(scope="module")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is required for HTTP concurrency e2e tests")

    parsed_url = make_url(url)
    if "test" not in (parsed_url.database or ""):
        pytest.fail("Refusing to run HTTP concurrency e2e outside a test database")

    return url


@pytest.fixture(scope="module")
def api_base_url(database_url: str) -> Iterator[str]:
    host = "127.0.0.1"
    port = _unused_local_port()
    base_url = f"http://{host}:{port}"
    log_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
    process = _start_uvicorn(database_url, host, port, log_file)

    try:
        asyncio.run(_wait_for_health(base_url, process, log_file))
        yield base_url
    finally:
        _stop_process(process)
        log_file.close()


@pytest.fixture(autouse=True)
def clean_http_concurrency_events(database_url: str) -> Iterator[None]:
    cleanup_events(database_url, event_id_prefixes=[HTTP_CONCURRENCY_EVENT_PREFIX])
    try:
        yield
    finally:
        cleanup_events(database_url, event_id_prefixes=[HTTP_CONCURRENCY_EVENT_PREFIX])


def test_concurrent_http_reservations_do_not_oversell(
    api_base_url: str,
    database_url: str,
) -> None:
    event_id = f"{HTTP_CONCURRENCY_EVENT_PREFIX}{uuid.uuid4().hex}"

    outcomes, snapshot = asyncio.run(_reserve_concurrently(api_base_url, event_id))

    counts = Counter(outcome.kind for outcome in outcomes)
    assert counts["reserved"] == EVENT_CAPACITY
    assert counts["sold_out"] == CONCURRENT_ATTEMPTS - EVENT_CAPACITY
    assert counts["unexpected_status"] == 0, _details(outcomes, "unexpected_status")
    assert counts["exception"] == 0, _details(outcomes, "exception")
    assert sum(counts.values()) == CONCURRENT_ATTEMPTS

    assert snapshot == {
        "id": event_id,
        "capacity": EVENT_CAPACITY,
        "base_price_cents": BASE_PRICE_CENTS,
        "sold_count": 0,
        "active_hold_count": EVENT_CAPACITY,
        "availability": 0,
        "live_price_cents": BASE_PRICE_CENTS,
    }
    assert _reservation_count(database_url, event_id) == EVENT_CAPACITY


async def _reserve_concurrently(
    api_base_url: str,
    event_id: str,
) -> tuple[list[WorkerResult], dict[str, object]]:
    limits = httpx.Limits(
        max_connections=CONCURRENT_ATTEMPTS,
        max_keepalive_connections=CONCURRENT_ATTEMPTS,
    )
    timeout = httpx.Timeout(10.0, connect=5.0)
    async with httpx.AsyncClient(
        base_url=api_base_url,
        limits=limits,
        timeout=timeout,
    ) as client:
        create_response = await client.post(
            "/events",
            json={
                "id": event_id,
                "capacity": EVENT_CAPACITY,
                "base_price_cents": BASE_PRICE_CENTS,
            },
        )
        assert create_response.status_code == 201, create_response.text

        outcomes = await _run_concurrently(lambda: _reserve_once(client, event_id))

        snapshot_response = await client.get(f"/events/{event_id}")
        assert snapshot_response.status_code == 200, snapshot_response.text
        return outcomes, snapshot_response.json()


async def _run_concurrently(
    operation: Callable[[], Awaitable[WorkerResult]],
) -> list[WorkerResult]:
    ready_count = 0
    ready_lock = asyncio.Lock()
    all_ready = asyncio.Event()
    start = asyncio.Event()

    async def worker() -> WorkerResult:
        nonlocal ready_count

        async with ready_lock:
            ready_count += 1
            if ready_count == CONCURRENT_ATTEMPTS:
                all_ready.set()

        # Workers are confirmed waiting before release. This is the closest
        # deterministic substitute for "same millisecond"; actual scheduling is
        # still controlled by the OS, event loop, network stack, and Uvicorn.
        await start.wait()
        return await operation()

    tasks = [asyncio.create_task(worker()) for _ in range(CONCURRENT_ATTEMPTS)]
    try:
        await asyncio.wait_for(all_ready.wait(), timeout=5.0)
        start.set()
        raw_outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        return [_normalize_worker_result(outcome) for outcome in raw_outcomes]
    finally:
        pending_tasks = [task for task in tasks if not task.done()]
        for task in pending_tasks:
            task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)


async def _reserve_once(
    client: httpx.AsyncClient,
    event_id: str,
) -> WorkerResult:
    try:
        response = await client.post(f"/events/{event_id}/reserve")
    except Exception as exc:
        return WorkerResult("exception", repr(exc))

    if response.status_code == 201:
        return WorkerResult("reserved")
    if response.status_code == 409 and _response_detail(response) == SOLD_OUT_DETAIL:
        return WorkerResult("sold_out")
    return WorkerResult("unexpected_status", f"{response.status_code}: {response.text}")


def _normalize_worker_result(result: WorkerResult | BaseException) -> WorkerResult:
    if isinstance(result, WorkerResult):
        return result
    return WorkerResult("exception", repr(result))


def _response_detail(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    detail = body.get("detail")
    return detail if isinstance(detail, str) else None


def _details(outcomes: list[WorkerResult], kind: str) -> list[str]:
    return [outcome.detail for outcome in outcomes if outcome.kind == kind]


def _reservation_count(database_url: str, event_id: str) -> int:
    session_factory = create_session_factory(database_url)
    engine = session_factory.kw["bind"]
    try:
        with session_factory() as session:
            return session.execute(
                select(func.count())
                .select_from(ReservationRecord)
                .where(ReservationRecord.event_id == event_id)
            ).scalar_one()
    finally:
        engine.dispose()


def _unused_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start_uvicorn(
    database_url: str,
    host: str,
    port: int,
    log_file,
) -> subprocess.Popen[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    env["PYTHONPATH"] = _prepend_pythonpath(
        str(Path(__file__).resolve().parents[2] / "src"),
        env.get("PYTHONPATH"),
    )
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "ticketmajor.main:app",
            "--host",
            host,
            "--port",
            str(port),
        ],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _prepend_pythonpath(path: str, existing: str | None) -> str:
    return path if not existing else f"{path}{os.pathsep}{existing}"


async def _wait_for_health(
    base_url: str,
    process: subprocess.Popen[str],
    log_file,
    timeout_seconds: float = 30.0,
) -> None:
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    async with httpx.AsyncClient(base_url=base_url, timeout=0.5) as client:
        while asyncio.get_running_loop().time() < deadline:
            if process.poll() is not None:
                pytest.fail(
                    "Uvicorn exited before /health became ready:\n"
                    f"{_process_output(log_file)}"
                )
            try:
                response = await client.get("/health")
            except httpx.HTTPError:
                await asyncio.sleep(0.05)
                continue
            if response.status_code == 200 and response.json() == {"status": "ok"}:
                return
            await asyncio.sleep(0.05)

    pytest.fail(
        f"Timed out waiting for {base_url}/health:\n{_process_output(log_file)}"
    )


def _process_output(log_file) -> str:
    log_file.flush()
    log_file.seek(0)
    return log_file.read()


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
