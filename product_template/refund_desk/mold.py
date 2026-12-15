"""The mold: the product's rules as a file (mold.yaml), written by the factory from discovery.

The app reads its policies from here, so a change order is a new mold (a data change with a record),
checked by the same tests, never a hunt through code.
"""

from __future__ import annotations

from dataclasses import fields
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from refund_desk.decide import US_EASTERN_DEC
from refund_desk.policy import POLICY_V1, Policy

DECIMALS = {"label_fee", "approval_limit", "incomplete_deduction", "late_credit_bonus"}
DATES = {"holiday_delivered_from", "holiday_delivered_to"}


def load_mold(path: str | Path) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def _when(x: Any) -> datetime | None:
    if x in (None, ""):
        return None
    dt = x if isinstance(x, datetime) else datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=US_EASTERN_DEC)


def policy_from(d: dict[str, Any]) -> Policy:
    known = {f.name for f in fields(Policy)}
    unknown = set(d) - known
    if unknown:
        raise ValueError(f"mold policy has fields the app does not know: {sorted(unknown)}")
    kw: dict[str, Any] = {}
    for k, v in d.items():
        if v is None:
            kw[k] = None
        elif k in DECIMALS:
            kw[k] = Decimal(str(v))
        elif k in DATES:
            kw[k] = v if isinstance(v, date) else date.fromisoformat(str(v))
        elif k == "effective_from":
            kw[k] = _when(v)
        else:
            kw[k] = v
    kw.setdefault("effective_from", None)
    return Policy(**kw)


def policies_from_mold(mold: dict[str, Any]) -> list[Policy]:
    raw = mold.get("policies") or []
    pols = [policy_from(p) for p in raw] if raw else [POLICY_V1]
    if pols[0].effective_from is not None:
        raise ValueError("the first policy must be in force from the start (effective_from: null)")
    return pols


def policy_to_dict(p: Policy) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in fields(Policy):
        v = getattr(p, f.name)
        if isinstance(v, Decimal):
            v = str(v)
        elif isinstance(v, datetime):
            v = v.isoformat()
        elif isinstance(v, date):
            v = v.isoformat()
        out[f.name] = v
    return out
