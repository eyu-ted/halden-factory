"""The run-end watchdog: when an app leaves RUN_ENDED, every app process stops and the harness exits."""

from __future__ import annotations

import time
from pathlib import Path

from factory import run_end


class Proc:
    def __init__(self, alive: bool) -> None:
        self.alive, self.terminated = alive, False

    def poll(self):  # noqa: ANN201
        return None if self.alive else 0

    def terminate(self) -> None:
        self.terminated, self.alive = True, False


async def test_a_run_end_mark_stops_the_apps_and_exits(tmp_path: Path) -> None:
    started = time.time() - 1
    old = tmp_path / "products" / "halden-trail-1" / "logs" / "1.0.0" / "RUN_ENDED"  # an earlier run's mark
    old.parent.mkdir(parents=True)
    old.write_text("x", encoding="utf-8")
    import os
    os.utime(old, (started - 3600, started - 3600))
    assert run_end.ended_marks(tmp_path, started) == []
    mark = tmp_path / "products" / "larkspur-pantry-1" / "logs" / "1.1.0" / "RUN_ENDED"
    mark.parent.mkdir(parents=True)
    mark.write_text("x", encoding="utf-8")
    live, retired = Proc(True), Proc(False)
    factory = type("F", (), {"procs": {("p", "1.1.0"): live, ("p", "1.0.0"): retired}})()
    exits: list[int] = []
    await run_end.watch_run_end(factory, tmp_path, since=started, every=0, exit_fn=exits.append)
    assert exits == [0] and live.terminated and not retired.terminated


def test_the_watchdog_can_be_turned_off() -> None:
    assert run_end.enabled({}) and not run_end.enabled({"FACTORY_STOP_ON_RUN_END": "0"})
