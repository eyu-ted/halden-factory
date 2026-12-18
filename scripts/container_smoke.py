"""Smoke-test the harness image the way the sandbox will run it.

    .venv/Scripts/python scripts/container_smoke.py [--image halden-factory:phase1] [--rehearse]

1. Starts the image with a throwaway registration secret and the front door on $PORT.
2. Waits for /health, then calls `describe` signed exactly as Sim Hours signs it (Bearer + HMAC).
3. Checks that a call with a wrong signature is refused (401).
4. With --rehearse: runs the full local shift rehearsal INSIDE the container (fake world, discovery, build,
   gate, app processes, change-over, re-sends), which tests the whole Linux path, not only the front door.

No key or .env goes into the container.
"""

from __future__ import annotations

import argparse
import secrets
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from factory.simcaller import call_tool_sync  # noqa: E402


def sh(*args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, check=check, timeout=timeout,
                          encoding="utf-8", errors="replace")


def front_door(image: str, port: int) -> bool:
    secret = secrets.token_hex(16)
    name = f"factory-smoke-{secrets.token_hex(3)}"
    sh("docker", "run", "-d", "--rm", "--name", name, "-p", f"{port}:8080", "-e", f"SIMHOURS_SIGNING_SECRET={secret}",
       image)
    ok = False
    try:
        with httpx.Client(timeout=10) as http:
            health = None
            for _ in range(60):
                try:
                    r = http.get(f"http://127.0.0.1:{port}/health")
                    if r.status_code == 200:
                        health = r.json()
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.5)
            print(f"health: {health}")
            if not health or not health.get("secret_loaded"):
                return False
            started = time.time()
            status, out = call_tool_sync(http, f"http://127.0.0.1:{port}/mcp", secret, "describe", {})
            took = time.time() - started
            print(f"describe: HTTP {status} in {took:.2f} s -> {out}")
            bad, _ = call_tool_sync(http, f"http://127.0.0.1:{port}/mcp", "wrong-secret", "describe", {})
            print(f"wrong signature: HTTP {bad}")
            ok = status == 200 and isinstance(out, dict) and out.get("contract_version") == "1" and took < 5 \
                and bad == 401
    finally:
        logs = sh("docker", "logs", name, check=False).stdout + sh("docker", "logs", name, check=False).stderr
        print("container log (tail):\n" + "\n".join(logs.strip().splitlines()[-8:]))
        sh("docker", "stop", "-t", "3", name, check=False)
    return ok


def rehearse(image: str) -> bool:
    started = time.time()
    p = sh("docker", "run", "--rm", image, "python", "scripts/rehearse.py", check=False, timeout=1200)
    out = (p.stdout + p.stderr).strip().splitlines()
    print(f"rehearsal inside the container: exit {p.returncode} after {time.time() - started:.0f} s")
    print("\n".join(out[-25:]))
    return p.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="halden-factory:phase1")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--rehearse", action="store_true")
    a = ap.parse_args()
    ok = front_door(a.image, a.port)
    print(f"front door: {'PASS' if ok else 'FAIL'}")
    if a.rehearse:
        r = rehearse(a.image)
        print(f"rehearsal: {'PASS' if r else 'FAIL'}")
        ok &= r
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
