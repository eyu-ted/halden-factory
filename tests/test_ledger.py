"""A stage's ledger row is the sum of the model calls it made (Phase 1's promise: figures that add up)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from factory.config import Settings
from factory.frontdoor import Factory
from factory.models import ModelHub
from factory.pipeline import Ctx
from factory.store import Store


def answer(tin: int, tout: int) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": tin, "completion_tokens": tout}})


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def factory(tmp_path: Path) -> Factory:
    settings = replace(Settings(), data_dir=tmp_path / "data", records_dir=tmp_path)
    replies = iter([answer(1000, 100), answer(500, 50), answer(300, 30)])
    hub = ModelHub(tmp_path / "ledger" / "model_calls.jsonl", kill_file=tmp_path / "data" / "KILL",
                   env={"GEMINI_API_KEY": "g", "NVIDIA_API_KEY": "n", "GEMINI_RPM": "0", "NVIDIA_RPM": "0"},
                   transport=httpx.MockTransport(lambda req: next(replies)))
    return Factory(settings, Store(tmp_path / "data" / "f.sqlite3"), hub=hub)


async def test_stage_row_equals_the_sum_of_its_calls(factory: Factory, tmp_path: Path) -> None:
    order = {"order_id": "o-1", "run_id": "run-1", "kind": "new_product", "product_id": "acme-1", "world": {}}
    factory.store.insert_order(order)
    ctx = Ctx(factory, order)

    async def work() -> str:
        await factory.hub.chat("builder", "plan it", purpose="plan")
        await factory.hub.chat("examiner", "check it", purpose="check")
        return "done"

    assert await ctx.stage("analyse", "building", work) == "done"
    await factory.hub.chat("cheap", "a call outside any stage")

    [row] = rows(tmp_path / "ledger" / "acme-1.jsonl")
    calls = [c for c in rows(tmp_path / "ledger" / "model_calls.jsonl")
             if c.get("event") == "call" and c["stage_run_id"] == row["stage_run_id"]]
    assert row["stage_run_id"].startswith("o-1:analyse:1:")
    assert row["model_calls"] == len(calls) == 2
    assert row["tokens_in"] == sum(c["tokens_in"] for c in calls) == 1500
    assert row["tokens_out"] == sum(c["tokens_out"] for c in calls) == 150
    assert row["cost_usd"] == pytest.approx(sum(c["cost_usd"] for c in calls))
    assert row["model"] == "gemini-3.5-flash-lite+nvidia/nemotron-3.5-lightning-30b-a3b"
    assert row["model_source"] == "local" and row["outcome"] == "ok"


async def test_a_failed_stage_still_writes_its_row_with_its_calls(factory: Factory, tmp_path: Path) -> None:
    order = {"order_id": "o-2", "run_id": "run-1", "kind": "new_product", "product_id": "acme-2", "world": {}}
    factory.store.insert_order(order)
    ctx = Ctx(factory, order)

    async def work() -> None:
        await factory.hub.chat("builder", "try")
        raise RuntimeError("gate failed: R6")

    with pytest.raises(RuntimeError):
        await ctx.stage("gate", "testing", work)
    [row] = rows(tmp_path / "ledger" / "acme-2.jsonl")
    assert row["outcome"].startswith("error: RuntimeError: gate failed")
    assert (row["model_calls"], row["tokens_in"], row["tokens_out"]) == (1, 1000, 100)


async def test_describe_lists_the_hubs_models(factory: Factory) -> None:
    assert factory.describe().models == ["gemini-3.5-flash-lite", "nvidia/nemotron-3.5-lightning-30b-a3b"]
