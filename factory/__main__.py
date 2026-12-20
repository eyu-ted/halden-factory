"""Start the harness: ``python -m factory`` (reads .env).

- Always: the HTTP front door on http://HOST:PORT/mcp (and /health), for HTTPS endpoints and local tests.
- When SIMHOURS_RELAY_KEY is set: the relay worker, which connects out to Sim Hours and serves the
  same tools through the relay inbox.
"""

from __future__ import annotations

import asyncio
import logging
import os

import uvicorn

from factory.config import load_settings
from factory.wiring import build

logging.getLogger("httpx").setLevel(logging.WARNING)

async def serve() -> None:
    from factory.awake import keep_awake

    print(keep_awake())  # a ranked run outlasts the PC's 3-hour idle sleep
    settings = load_settings()
    app, factory = build(settings)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_level="info"))
    jobs = [server.serve()]
    relay_key, relay_url = os.environ.get("SIMHOURS_RELAY_KEY", ""), os.environ.get("SIMHOURS_RELAY_URL", "")
    if relay_key and relay_url:
        from factory.relay import RelayWorker

        worker = RelayWorker(factory, relay_url, relay_key, pollers=int(os.environ.get("RELAY_POLLERS", "1")))
        factory.relay = worker
        jobs.append(worker.run())
        print(f"relay worker: polling {relay_url} with {worker.pollers} pollers")
    else:
        print("relay worker: off (SIMHOURS_RELAY_KEY or SIMHOURS_RELAY_URL not set)")
    if not settings.secret:
        print("note: SIMHOURS_SIGNING_SECRET is not set; the HTTPS /mcp door refuses every call (401).")
    from factory import run_end

    if run_end.enabled():
        jobs.append(run_end.watch_run_end(factory, settings.data_dir))
        print("run-end watchdog: on (when an app hears run_ended, the apps stop and the harness exits)")
    print(f"front door on http://{settings.host}:{settings.port}/mcp  (health: /health)")
    if os.environ.get("FACTORY_PIPELINE", "probe") == "full":
        from factory.pipeline import resume_unreached

        async def resume() -> None:
            await asyncio.sleep(2)  # the front door first
            again = await resume_unreached(factory)
            if again:
                print(f"resumed orders that could not reach the world: {again}", flush=True)
        jobs.append(resume())
    await asyncio.gather(*jobs)


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
