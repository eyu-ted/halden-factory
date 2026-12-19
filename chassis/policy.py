"""Policies: every number the rules use, by version, from the mold. Harness-owned.

mold.yaml holds `policies: [{version, effective_from, params}]`. A change order adds a version with the time it
takes effect; a request uses the policy in force when it was OPENED, so old requests keep old rules and a re-sent
request gets the same decision. params are flat: {"approval_limit": "250", "R1.window_days": "30", ...}.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from .tools import to_datetime


@dataclass(frozen=True)
class Policy:
    version: str
    effective_from: datetime | None  # None: in force from the start
    params: dict[str, Any] = field(default_factory=dict)

    def get(self, name: str, default: Any = None) -> Any:
        return self.params.get(name, default)

    def number(self, name: str, default: Decimal | int | str | None = None) -> Decimal:
        """A param as a Decimal ("$250" and "250 USD" read as 250). Raises KeyError when absent with no default."""
        raw = self.params.get(name, default)
        if raw is None:
            raise KeyError(f"policy {self.version} has no {name!r}")
        text = str(raw).replace(",", "").replace("$", "").strip()
        m = re.match(r"^[^\d-]{0,12}?(-?\d+(?:\.\d+)?)", text)  # the first number: "$250; above $250 ..." is 250
        try:
            if m is None:
                raise InvalidOperation(text)
            return Decimal(m.group(1))
        except InvalidOperation as exc:
            raise ValueError(f"policy {self.version}: {name}={raw!r} is not a number") from exc

    @property
    def approval_limit(self) -> Decimal | None:
        """Money above this waits for a person's approval (exactly this does not). None: no limit known. A value
        with no number in it ("not stated", "unknown": discovery's words for an answer it never got) is no limit
        known too, never a crash: the plan's own approval step and the other guards still hold."""
        for name in ("approval_limit", "money.approval_limit"):
            raw = self.params.get(name)
            if raw in (None, "") or not re.search(r"\d", str(raw)):
                continue
            return self.number(name)
        return None


def load_mold(path: str | Path) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def policies_from_mold(mold: dict[str, Any]) -> list[Policy]:
    raw = mold.get("policies") or [{"version": "v1", "effective_from": None, "params": {}}]
    pols = [Policy(version=str(p.get("version") or f"v{i + 1}"), effective_from=to_datetime(p.get("effective_from")),
                   params=dict(p.get("params") or {})) for i, p in enumerate(raw)]
    if pols[0].effective_from is not None:
        raise ValueError("the first policy must be in force from the start (effective_from: null)")
    return pols


def policy_for(at: datetime | None, policies: list[Any]) -> Any:
    """The newest policy whose effective_from is at or before `at` (works for any policy with those fields)."""
    if at is None:
        return policies[-1]
    in_force = [p for p in policies if p.effective_from is None or p.effective_from <= at]
    if not in_force:
        return policies[0]
    return max(in_force, key=lambda p: (p.effective_from is not None,
                                        p.effective_from.timestamp() if p.effective_from else 0.0))


def policy_by_version(policies: list[Any], version: str) -> Any:
    return next((p for p in policies if p.version == version), policies[-1])
