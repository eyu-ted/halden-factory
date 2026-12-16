"""Settings, read once from the environment (and from ``.env`` next to the repo root, if present).

Secrets (the Sim Hours registration secret, model keys) only ever come from here. They are never
logged and never written to any committed file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HARNESS_NAME = "halden-factory"
HARNESS_VERSION = "0.1.0"


def load_dotenv(path: Path) -> None:
    """A tiny .env reader: KEY=VALUE lines, # comments. Never overrides a variable already set."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    secret: str = ""  # the Sim Hours registration secret (Bearer + HMAC key)
    port: int = 8080
    host: str = "127.0.0.1"
    public_url: str = ""  # the https address Sim Hours calls, e.g. https://x.ngrok-free.app
    repo_url: str = ""  # the harness repo, reported by describe
    data_dir: Path = ROOT / "data"  # git-ignored: SQLite, raw logs, tokens
    records_dir: Path = ROOT  # committed records: ledger/, conversations/, deliveries/
    gemini_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # what the platform counts as answered in time: run 4 (slow world) had every answer under 50 s on time
    # and every one over 60 s late, so we answer by 35 s (deadline - 15) and finish slow work in the background
    deliver_deadline_s: float = 50.0
    max_skew_s: int = 300
    extra: dict[str, str] = field(default_factory=dict)


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    env = os.environ
    return Settings(
        secret=env.get("SIMHOURS_SIGNING_SECRET") or env.get("SIMHOURS_SECRET", ""),
        port=int(env.get("PORT", "8080")),
        host=env.get("HOST", "127.0.0.1"),
        public_url=env.get("PUBLIC_URL", "").rstrip("/"),
        repo_url=env.get("HARNESS_REPO_URL", ""),
        data_dir=Path(env.get("FACTORY_DATA_DIR", str(ROOT / "data"))),
        records_dir=Path(env.get("FACTORY_RECORDS_DIR", str(ROOT))),
        gemini_key=env.get("GEMINI_API_KEY", ""),
        gemini_model=env.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        deliver_deadline_s=float(env.get("DELIVER_DEADLINE_S", "50")),
        max_skew_s=int(env.get("SIGNATURE_MAX_SKEW_S", "300")),
    )
