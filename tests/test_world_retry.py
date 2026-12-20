"""Fix 20 (run 8): an order whose first call met a world outage waits and starts again instead of failing."""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from factory import pipeline


class Store:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row

    def get_order(self, oid: str) -> dict[str, Any]:
        return self.row

    def set_order(self, oid: str, **kw: Any) -> None:
        self.row.update({k: v for k, v in kw.items() if v is not None})

    def orders(self) -> list[dict[str, Any]]:
        return [self.row]


def factory(tmp_path: Path, row: dict[str, Any]) -> Any:
    spawned: list[Any] = []
    f = SimpleNamespace(store=Store(row), settings=SimpleNamespace(data_dir=tmp_path), spawned=spawned)
    f.spawn = lambda coro, label: (spawned.append(label), coro.close())
    return f


def test_transient_failures_are_told_apart() -> None:
    assert pipeline.transient(httpx.ConnectTimeout(""))
    assert pipeline.transient(RuntimeError("ConnectError: All connection attempts failed"))
    assert not pipeline.transient(RuntimeError("not released: 12 of 22 cases fail"))


async def test_world_outage_at_the_first_stage_is_retried(tmp_path: Path, monkeypatch: Any) -> None:
    row = {"order_id": "o1", "stage": "world", "state": "queued"}
    tries: list[int] = []

    async def one(f: Any, order: Any) -> None:
        tries.append(1)
        if len(tries) < 3:
            raise httpx.ConnectTimeout("")

    async def no_sleep(s: float) -> None:
        return None

    monkeypatch.setattr(pipeline, "_one_pipeline", one)
    monkeypatch.setattr(pipeline.asyncio, "sleep", no_sleep)
    await pipeline.full_pipeline(factory(tmp_path, row), {"order_id": "o1"})
    assert len(tries) == 3


async def test_a_failure_after_the_world_stage_is_not_retried(tmp_path: Path, monkeypatch: Any) -> None:
    row = {"order_id": "o1", "stage": "make", "state": "failed"}

    async def one(f: Any, order: Any) -> None:
        raise httpx.ConnectTimeout("")

    monkeypatch.setattr(pipeline, "_one_pipeline", one)
    try:
        await pipeline.full_pipeline(factory(tmp_path, row), {"order_id": "o1"})
        raise AssertionError("should raise")
    except httpx.ConnectTimeout:
        pass


async def test_an_unreached_order_of_an_open_run_resumes_at_start(tmp_path: Path) -> None:
    later = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + 3600))
    row = {"order_id": "o1", "state": "failed", "stage": "world", "note": "ConnectTimeout: ",
           "world": {"expires_at": later}}
    f = factory(tmp_path, row)
    assert await pipeline.resume_unreached(f) == ["o1"] and f.spawned == ["pipeline:o1"]
    row.update(state="failed", stage="make", note="not released")
    assert await pipeline.resume_unreached(f) == []
