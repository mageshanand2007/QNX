"""Host verification entry point for Python L0/L1 tests and C host suites."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent


def run_pytest() -> int:
    print("[HOST] Running Python L0/L1 test suite (pytest)...")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "tests/host"],
        cwd=str(REPO_ROOT),
    )
    return proc.returncode


def run_c_suites() -> int:
    gcc = shutil.which("gcc")
    make = shutil.which("make")
    if gcc is None or make is None:
        missing = [name for name, path in (("gcc", gcc), ("make", make)) if path is None]
        print(
            "[HOST] ERROR: Cannot run C unit/simulation tests; missing host tools: "
            + ", ".join(missing)
        )
        print(
            "[HOST] Install GCC + GNU Make (Ubuntu 24.04/WSL2 or MSYS2 MinGW-w64) "
            "and re-run with --with-c."
        )
        return 2

    for suite in ("tests/driver", "tests/sim"):
        print(f"[HOST] Running C suite: {suite} ...")
        proc = subprocess.run([make, "-C", suite, "test"], cwd=str(REPO_ROOT))
        if proc.returncode != 0:
            return proc.returncode
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run host verification suites.")
    parser.add_argument(
        "--with-c",
        action="store_true",
        help="Also compile and run tests/driver and tests/sim via gcc/make.",
    )
    args = parser.parse_args()

    rc = run_pytest()
    if rc != 0:
        return rc
    if args.with_c:
        return run_c_suites()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
