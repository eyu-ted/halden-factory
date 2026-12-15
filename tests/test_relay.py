"""The relay worker answers each inbox item once, through the same Factory methods as the HTTPS door."""

from __future__ import annotations

import asyncio
from typing import Any

from factory.config import Settings
from factory.frontdoor import Factory
from factory.relay import RelayWorker
from factory.store import Store


class FakeRelay:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = list(items)
        self.replies: list[dict[str, Any]] = []
        self.acks: list[str] = []

    async def call(self, name: str, args: dict[str, Any], retry: bool = True) -> Any:
        if name == "endpoint_inbox_next":
            if self.items:
                return {"item": self.items.pop(0)}
            await asyncio.sleep(0.01)
            return {"item": None}
        if name == "endpoint_inbox_ack":
            self.acks.append(args["message_id"])
            return {"ok": True}
        if name == "endpoint_reply":
            self.replies.append(args)
            return {"status": "accepted"}
        raise AssertionError(name)


async def test_relay_items(tmp_path):
    store = Store(":memory:")
    factory = Factory(Settings(secret="s", data_dir=tmp_path / "d", records_dir=tmp_path), store)
    seen_hooks: list[str] = []

    async def on_webhook(run_id, type_, webhook_id, body):
        seen_hooks.append(webhook_id)

    factory.on_webhook = on_webhook
    order = {"order_id": "o1", "client_name": "Halden Trail", "kind": "new_product", "world": {}}
    items = [
        {"message_id": "m1", "kind": "health", "tool": "describe", "args": {}},
        {"message_id": "m2", "kind": "call", "tool": "submit_order", "args": order, "run_id": "r1"},
        {"message_id": "m3", "kind": "call", "tool": "deliver",
         "args": {"product_id": "p", "request_id": "q1", "kind": "ticket.created", "payload": {}}},
        {"message_id": "m4", "kind": "webhook", "type": "approval.decided", "webhook_id": "w1", "body": {"x": 1}},
        {"message_id": "m5", "kind": "webhook", "type": "approval.decided", "webhook_id": "w1", "body": {"x": 1}},
    ]
    fake = FakeRelay(items)
    worker = RelayWorker(factory, "u", "k", pollers=2, client=fake, wait_s=0)
    task = asyncio.create_task(worker.run())
    for _ in range(200):
        if len(fake.replies) >= 5:
            break
        await asyncio.sleep(0.01)
    await worker.stop()
    task.cancel()
    by_id = {r["message_id"]: r for r in fake.replies}
    assert by_id["m1"]["output"]["contract_version"] == "1"
    assert by_id["m2"]["output"]["accepted"] is True and store.get_order("o1")["run_id"] == "r1"
    assert by_id["m3"]["output"]["status"] == "rejected"
    assert by_id["m4"]["output"] == {} and by_id["m5"]["output"] == {}
    assert seen_hooks == ["w1"]  # the repeated webhook_id did nothing the second time

    # the same message_id again: the first answer again, and the tool is not run twice
    before = len(store.orders())
    await worker.handle({"message_id": "m2", "kind": "call", "tool": "submit_order", "args": order})
    assert len(store.orders()) == before
    assert fake.replies[-1]["output"] == by_id["m2"]["output"]
