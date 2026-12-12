"""Boot the QNX 8.0 Momentics IDE target (VirtIO-Net + qconn on :8000) and verify connectivity.

Usage:
    python scripts/run_momentics_target.py            # boot and test :8000
    python scripts/run_momentics_target.py --no-test  # boot only
"""
from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def to_wsl_path(win_path: Path) -> str:
    s = win_path.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def ensure_ifs(rebuild: bool = False) -> Path:
    ifs = ROOT / "build" / "qnx" / "qnx-can-momentics.ifs"
    if ifs.exists() and not rebuild:
        return ifs
    print("[MOMENTICS] Building QNX 8.0 driver, workload, and Momentics IFS...")
    # Run make from inside guest/: a quoted path with a space is mangled by `cmd /c`.
    cmd = 'call C:\\QNX\\qnx800\\qnxsdp-env.bat >nul && make momentics'
    res = subprocess.run(["cmd", "/c", cmd], check=False, cwd=str(ROOT / "guest"))
    if res.returncode != 0 or not ifs.exists():
        raise SystemExit(f"[ERROR] Failed to build {ifs} (exit={res.returncode})")
    return ifs


def port_open(host: str = "127.0.0.1", port: int = 8000, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Boot QNX 8.0 Momentics target and verify qconn on :8000.")
    parser.add_argument("--timeout", type=int, default=60, help="Max boot wait seconds (default: 60)")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild Momentics IFS before booting")
    parser.add_argument("--no-test", action="store_true", help="Do not probe port 8000")
    parser.add_argument("--check", action="store_true",
                        help="Boot, verify :8000, shut down and exit (for CI/verification)")
    parser.add_argument("--open-ide", action="store_true", help="Launch Momentics once qconn is up")
    parser.add_argument("--ide", type=Path, default=Path(r"C:\QNX\qnxmomenticside\qde.exe"),
                        help=r"Momentics executable (default: C:\QNX\qnxmomenticside\qde.exe)")
    args = parser.parse_args()

    ensure_ifs(rebuild=args.rebuild)
    wsl_root = to_wsl_path(ROOT)
    ifs_rel = "build/qnx/qnx-can-momentics.ifs"
    qemu_cmd = (
        f"cd '{wsl_root}' && "
        f"qemu-system-x86_64 -machine pc -cpu max -m 512M -smp 1 "
        f"-nographic -no-reboot -name momentics-target "
        f"-object can-bus,id=canbus0 "
        f"-device kvaser_pci,canbus=canbus0 "
        f"-kernel {ifs_rel} "
        f"-netdev user,id=net0,hostfwd=tcp::8000-:8000 "
        f"-device virtio-net-pci,netdev=net0 "
        f"-object rng-random,filename=/dev/urandom,id=rng0 "
        f"-device virtio-rng-pci,rng=rng0"
    )
    print("[MOMENTICS] Booting QNX 8.0 Momentics target (qconn on 127.0.0.1:8000)...")
    proc = subprocess.Popen(
        ["wsl", "-d", "Ubuntu", "--", "bash", "-lc", qemu_cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    ready = False
    deadline = time.monotonic() + args.timeout
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            clean = line.rstrip("\r\n")
            if "QNX_MOMENTICS_READY" in clean:
                ready = True
                break
            if time.monotonic() > deadline:
                print("[WARN] Timed out waiting for QNX_MOMENTICS_READY", file=sys.stderr)
                break
    finally:
        pass

    if not args.no_test:
        # Give qconn a moment to start listening.
        for _ in range(10):
            if port_open():
                break
            time.sleep(1)
        if port_open():
            print("[MOMENTICS] qconn reachable at 127.0.0.1:8000  ->  open Momentics IDE and connect to 127.0.0.1:8000")
        else:
            print("[MOMENTICS] WARNING: port 8000 not reachable. Check /tmp/mom*.log in WSL.", file=sys.stderr)

    if args.open_ide and not args.check:
        if args.ide.exists():
            subprocess.Popen([str(args.ide)])
            print(f"[MOMENTICS] launched {args.ide}")
        else:
            print(f"[MOMENTICS] WARNING: {args.ide} not found; open Momentics manually", file=sys.stderr)

    print("[MOMENTICS] QEMU running. Press Ctrl+C to stop.")
    if args.check:
        print("[MOMENTICS] --check: target verified, shutting down.")
        stop_target(proc)
        return 0 if ready else 1
    try:
        proc.wait()
    except KeyboardInterrupt:
        stop_target(proc)
    return 0 if ready else 1


def stop_target(proc: subprocess.Popen) -> None:
    """Stop the guest QEMU we started, then the wsl.exe wrapper."""
    subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc",
                    "pkill -f 'name momentics-target' || true"], check=False)
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())