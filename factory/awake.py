"""Keep the PC awake while the harness runs.

Why: this PC's power plan sleeps after 3 hours idle on mains power (``powercfg``, 18 Dec), and a ranked run lasts
longer than that. Relay polling is network traffic, which does not count as activity, so Windows would sleep
mid-run and the run would stop answering. Windows' SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
stops idle sleep for as long as the thread that asked lives. Here that is the harness's main thread, so the hold
ends by itself when the harness stops. Closing the lid, or pressing sleep, still sleeps the PC. Nothing changes
in the power plan. Elsewhere (Linux, the sandbox's Docker image) there is nothing to do. KEEP_AWAKE=0 turns it off.
"""

from __future__ import annotations

import os
import sys

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake(env: dict[str, str] | None = None) -> str:
    """Ask Windows not to sleep from idle while this process runs. Returns one line for the start-up log."""
    env = os.environ if env is None else env
    if str(env.get("KEEP_AWAKE", "1")).strip().lower() in ("0", "false", "no", "off"):
        return "keep-awake: off (KEEP_AWAKE=0)"
    if sys.platform != "win32":
        return "keep-awake: not Windows, nothing to do"
    try:
        import ctypes

        ok = ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 - staying awake is a help, never a reason not to start
        return f"keep-awake: failed ({type(exc).__name__}: {exc})"
    if not ok:
        return "keep-awake: Windows refused the request"
    return "keep-awake: on (no idle sleep while the harness runs; closing the lid still sleeps the PC)"
