"""The web app around the desk, and the mold it reads its policies from."""

from __future__ import annotations

from decimal import Decimal as D
from pathlib import Path

import httpx
from fakeworld import FakeWorld

from refund_desk.mold import load_mold, policies_from_mold, policy_to_dict
from refund_desk.policy import POLICY_V1, holiday_policy
from refund_desk.decide import US_EASTERN_DEC
from refund_desk.server import build_desk, create_app

ROOT = Path(__file__).resolve().parents[1]


def test_mold_starts_with_policy_v1_and_later_policies_start_later():
    pols = policies_from_mold(load_mold(ROOT / "mold.yaml"))
    assert pols[0] == POLICY_V1
    assert all(p.effective_from is not None for p in pols[1:])


def test_policy_round_trips_through_the_mold():
    from datetime import datetime
    v2 = holiday_policy(datetime(2026, 12, 14, 14, tzinfo=US_EASTERN_DEC))
    again = policies_from_mold({"policies": [policy_to_dict(POLICY_V1), policy_to_dict(v2)]})
    assert again == [POLICY_V1, v2]


async def test_deliver_over_http(tmp_path):
    w = FakeWorld()
    w.add_order("O1", "2026-12-01", [{"line_id": "L1", "name": "Rain jacket", "price_paid": "180.00"}])
    w.add_ticket("T1", "Return the rain jacket, tags on, too big.", "2026-12-14T09:00:00-05:00", order_id="O1")
    desk = build_desk({"APP_VERSION": "1.0.0", "MOLD_PATH": str(ROOT / "mold.yaml"),
                       "PRODUCT_DB": str(tmp_path / "p.db"), "LOG_DIR": str(tmp_path)}, world=w)
    app = create_app(desk)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as c:
        assert (await c.get("/health")).json()["version"] == "1.0.0"
        r = await c.post("/deliver", json={"request_id": "r1", "kind": "ticket.created",
                                           "virtual_now": "2026-12-14T09:00:00-05:00",
                                           "payload": {"ticket_id": "T1", "order_id": "O1"}, "budget_s": 30})
        body = r.json()
    assert body["status"] == "handled" and body["version"] == "1.0.0"
    assert w.paid_total() == D("172.00")
