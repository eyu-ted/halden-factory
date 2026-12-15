"""Call a running front door the way Sim Hours does (signed with SIMHOURS_SECRET from .env).

Examples (from delivery-harness/):
  .venv/Scripts/python scripts/fake_simhours.py describe
  .venv/Scripts/python scripts/fake_simhours.py status <order_id>
  .venv/Scripts/python scripts/fake_simhours.py deliver <product_id> <request_id> ticket.created '{"ticket_id":"T1"}'
  .venv/Scripts/python scripts/fake_simhours.py --url https://<your-domain>/mcp describe     # through the tunnel
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from factory.config import load_settings  # noqa: E402
from factory.simcaller import call_tool_sync  # noqa: E402


def main() -> None:
    s = load_settings()
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=f"http://127.0.0.1:{s.port}/mcp")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("describe")
    st = sub.add_parser("status")
    st.add_argument("order_id")
    d = sub.add_parser("deliver")
    d.add_argument("product_id")
    d.add_argument("request_id")
    d.add_argument("kind")
    d.add_argument("payload", nargs="?", default="{}")
    a = p.parse_args()
    if not s.secret:
        sys.exit("SIMHOURS_SECRET is empty in .env")
    with httpx.Client(timeout=130) as client:
        if a.cmd == "describe":
            out = call_tool_sync(client, a.url, s.secret, "describe", {})
        elif a.cmd == "status":
            out = call_tool_sync(client, a.url, s.secret, "order_status", {"order_id": a.order_id})
        else:
            out = call_tool_sync(client, a.url, s.secret, "deliver", {
                "product_id": a.product_id, "request_id": a.request_id, "kind": a.kind,
                "virtual_now": "2026-12-14T08:00:00-05:00", "payload": json.loads(a.payload)})
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
