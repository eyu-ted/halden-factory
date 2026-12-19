"""The harness keeps the PC awake while it runs (the power plan sleeps after 3 hours idle)."""

import sys

import pytest

from factory.awake import keep_awake


def test_keep_awake_can_be_turned_off() -> None:
    assert keep_awake({"KEEP_AWAKE": "0"}).startswith("keep-awake: off")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_keep_awake_asks_windows() -> None:
    assert keep_awake({}).startswith("keep-awake: on")


def test_keep_awake_does_nothing_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert keep_awake({}) == "keep-awake: not Windows, nothing to do"
