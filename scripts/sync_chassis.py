"""Copy the harness's chassis/ into a product, or check that a product's copy is unchanged.

    python scripts/sync_chassis.py examples/halden_on_chassis/refund_desk/chassis          # install
    python scripts/sync_chassis.py --check examples/halden_on_chassis/refund_desk/chassis  # verify only
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory.chassis_kit import digest, install, verify  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dest", nargs="+")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    bad = 0
    for d in a.dest:
        if a.check:
            same, differ = verify(Path(d))
            print(f"{'SAME' if same else 'DIFFERENT'}  {d}" + ("" if same else f"  ({', '.join(differ)})"))
            bad += not same
        else:
            print(f"installed {d}  sha256={install(Path(d))[:16]}  (harness {digest()[:16]})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
