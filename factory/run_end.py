"""Stop everything when the run ends. Harness code.

Sim Hours, 19 Dec 2026: "Stop your harness as soon as a run ends (that is taking a toll in the system). Harnesses
that keep calling after their run has finished, with expired tokens, add load for everyone." Larkspur run 2 closed
at 12:11 UTC; its app kept retrying deferred tickets (140 more calls) and the relay worker kept polling until the
harness was stopped by hand at 13:00.

An app that hears ``run_ended`` from the world stops calling it and leaves ``RUN_ENDED`` next to its logs
(chassis/world.py). This watchdog sees the file, stops every app process, and exits the harness, so the relay
worker stops polling too. Start the harness again for the next run (preflight wants a fresh start anyway).
FACTORY_STOP_ON_RUN_END=0 turns it off.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


def ended_marks(data_dir: Path, since: float) -> list[Path]:
    """RUN_ENDED files an app wrote after the harness started (older ones belong to earlier runs)."""
    out = []
    for p in (Path(data_dir) / "products").glob("*/logs/*/RUN_ENDED"):
        try:
            if p.stat().st_mtime >= since:
                out.append(p)
        except OSError:
            continue
    return out


def stop_apps(factory: Any) -> int:
    """Terminate every app process the harness started. Returns how many were still running."""
    n = 0
    for key, proc in list(getattr(factory, "procs", {}).items()):
        try:
            if proc.poll() is None:
                proc.terminate()
                n += 1
        except Exception:  # noqa: BLE001  (one stuck process must not keep the rest running)
            continue
    return n


async def watch_run_end(factory: Any, data_dir: Path, *, since: float | None = None, every: float = 15.0,
                        exit_fn: Callable[[int], Any] = os._exit) -> None:
    since = time.time() if since is None else since
    while True:
        await asyncio.sleep(every)
        marks = ended_marks(data_dir, since)
        if not marks:
            continue
        n = stop_apps(factory)
        names = ", ".join(sorted({m.parent.parent.parent.name for m in marks}))
        print(f"run ended ({names}): stopped {n} app process(es); the harness exits now. "
              f"Start it again for the next run.", flush=True)
        exit_fn(0)
        return


def enabled(env: dict[str, str] | None = None) -> bool:
    return (env if env is not None else os.environ).get("FACTORY_STOP_ON_RUN_END", "1").strip() not in ("0", "no",
                                                                                                         "false")
