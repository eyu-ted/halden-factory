"""Before every ranked run: is the harness clean, fresh and alone?  ``python scripts/preflight.py``

Why: ranked run 2 reused run 1's order id (halden-order-1) and ticket ids (TK-101...). The harness still
held run 1's state, so it replayed run 1's answer, started no build, and would have answered every
ticket from run 1. A ranked run needs a data folder with no earlier run in it.

Checks (each prints PASS or FAIL; exit code 1 on any FAIL):
1. no earlier run's orders or deliveries in data/factory.sqlite3 (contract-check rows are fine);
2. no product folders in data/products/ or workspace/products/ (contract-check ones are fine);
3. exactly one harness process, started after the newest code change;
4. the front door answers /health.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK_PREFIX = "check-"
fails = 0


def report(ok: bool, what: str) -> None:
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {what}")


def earlier_runs() -> None:
    db_path = ROOT / "data" / "factory.sqlite3"
    if not db_path.exists():
        report(True, "no harness database yet (a fresh start)")
        return
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    orders = [(o, r) for o, r in db.execute("SELECT order_id, run_id FROM orders")
              if not str(o).startswith(CHECK_PREFIX)]
    deliveries = db.execute("SELECT COUNT(*) FROM deliveries WHERE product_id NOT LIKE ?",
                            (CHECK_PREFIX + "%",)).fetchone()[0]
    report(not orders, f"no earlier run's orders in the database {orders or ''}")
    report(deliveries == 0, f"no earlier run's deliveries in the database ({deliveries} found)")


def product_folders() -> None:
    for folder in (ROOT / "data" / "products", ROOT / "workspace" / "products"):
        left = [p.name for p in folder.glob("*") if p.is_dir() and not p.name.startswith(CHECK_PREFIX)] \
            if folder.exists() else []
        report(not left, f"no earlier product folders in {folder.relative_to(ROOT)} {left or ''}")


def harness_process() -> None:
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '-m factory' -and "
          "$_.Name -match 'python' } | ForEach-Object { $_.CreationDate.ToString('o') }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=60).stdout.split()
    except (OSError, subprocess.SubprocessError) as exc:
        report(False, f"could not list processes: {exc}")
        return
    # A Windows venv python starts the real interpreter as a child: one harness shows as two processes.
    report(1 <= len(out) <= 2, f"one harness running ({len(out)} python process(es) with -m factory)")
    if not out:
        return
    started = min(datetime.fromisoformat(s[:26]).timestamp() for s in out)
    code = [p for d in ("factory", "product_template") for p in (ROOT / d).rglob("*")
            if p.suffix in (".py", ".yaml") and "__pycache__" not in p.parts]
    newest = max(code, key=lambda p: p.stat().st_mtime)
    report(started > newest.stat().st_mtime,
           f"harness started after the newest code change ({newest.relative_to(ROOT)})")


def health() -> None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=5) as r:
            report(r.status == 200, f"front door /health answers {r.status} {json.loads(r.read() or b'{}')}")
    except OSError as exc:
        report(False, f"front door /health: {exc}")


if __name__ == "__main__":
    earlier_runs()
    product_folders()
    harness_process()
    health()
    print("READY for a ranked run" if not fails else f"NOT READY: {fails} check(s) failed")
    sys.exit(1 if fails else 0)
