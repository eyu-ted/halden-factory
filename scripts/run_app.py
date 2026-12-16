"""Start one app version from its release folder with its saved settings (no secrets on the command line).

    python scripts/run_app.py data/products/<pid>/releases/<version>.env.json
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

spec_path = Path(sys.argv[1]).resolve()
spec = json.loads(spec_path.read_text(encoding="utf-8"))
folder = spec_path.parent / spec["APP_VERSION"]
os.environ.update(spec)
os.chdir(folder)
sys.path.insert(0, str(folder))
Path(spec["LOG_DIR"]).mkdir(parents=True, exist_ok=True)

from refund_desk.server import main  # noqa: E402

main()
