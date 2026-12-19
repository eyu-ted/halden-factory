"""Append-only JSONL logs.

- data/raw/frontdoor.jsonl: every call to the front door with its auth verdict (git-ignored; tokens
  are redacted anyway, so a log can be shown without leaking anything).
- the committed records (ledger/, conversations/, deliveries/) are written through ``append``.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()

SECRET_KEYS = {"factory_token", "app_token", "token", "api_key", "key", "secret", "authorization",
               "x-simhours-signature", "webhook-signature", "password"}


def is_secret_key(name: str) -> bool:
    n = name.lower()
    return n in SECRET_KEYS or n.endswith(("_token", "_secret", "_api_key")) or n == "apikey"


def redact(value: Any) -> Any:
    """Copy of ``value`` with every secret-looking field replaced by a marker that keeps its length."""
    if isinstance(value, dict):
        return {k: (f"<redacted len={len(str(v))}>" if is_secret_key(str(k)) and v else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def append(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"ts": round(time.time(), 3), **record}, default=str, ensure_ascii=False)
    with _LOCK, path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def frontdoor_logger(path: Path):
    """The SignatureGuard hook: log method, path, headers (secrets redacted), JSON body, verdict."""

    def log(req: dict[str, Any]) -> None:
        raw: bytes = req["body"]
        try:
            body: Any = json.loads(raw) if raw else None
        except (ValueError, UnicodeDecodeError):
            body = {"_unparsed_bytes": len(raw)}
        verdict = req["verdict"]
        append(path, {
            "method": req["method"], "path": req["path"],
            "headers": redact(req["headers"]),
            "body": redact(body),
            "auth": {"ok": verdict.ok, "scheme": verdict.scheme, "reason": verdict.reason},
        })

    return log
