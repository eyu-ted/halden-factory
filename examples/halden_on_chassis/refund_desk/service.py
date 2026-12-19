"""The desk: Halden's product module (refund_desk/product.py) run by the chassis engine.

    ticket.created   -> gather facts (ticket, order, returns) -> read -> decide -> act -> reply/status
    approval.decided -> (once per event) pay what was approved, or hand to a person if rejected
    refund.settled   -> record it
    schedule.*       -> nothing to do for this product

Everything that must never go wrong (claimed keys, the money guard, approvals, background retries) is the
chassis's: refund_desk/chassis/engine.py. This class only keeps the desk's old constructor.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from refund_desk import product
from refund_desk.chassis.engine import Engine


class Desk(Engine):
    def __init__(self, world: Any, tools: dict[str, dict[str, Any]], store: Any, reader: Any,
                 policies: list[Any], version: str, log_dir: Path) -> None:
        super().__init__(world, tools, store, product, policies, version, Path(log_dir), reader=reader)
