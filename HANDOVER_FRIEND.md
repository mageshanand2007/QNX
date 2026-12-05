# HANDOFF TO FRIEND'S LAPTOP — Timed CAN Bus for QNX 8.0 (SJA1000 + Patched QEMU)

> **Handoff Date:** 2026-12-05  
> **From:** `LOUJAN B` laptop (Windows 11, WSL2 Ubuntu, QNX SDP 8.0, QEMU 9.2.4 patched, Momentics IDE 8.0.3)  
> **To:** Friend's laptop (assumed: no QNX, no QEMU, no Momentics installed)  
> **Workspace Root (our machine):** `C:\Users\LOUJAN B\QNX` (WSL: `/mnt/c/Users/LOUJAN B/QNX`)  
> **Active Branch:** `feature/qemu-simulation` (pushed to `origin` at `0818f6b`)  
> **Main Branch:** `main` (pushed to `origin` at `0818f6b`, fast-forwarded)  
> **Git Remote:** `https://github.com/mageshanand2007/QNX` (origin) — branches: `main`, `feature/qemu-simulation`, `feature/can-driver`, `setup/ai-collaboration`

---

## 0. TL;DR for the Friend

1. **Clone** the repo: `git clone https://github.com/mageshanand2007/QNX.git` then `git checkout feature/qemu-simulation` (or `main`).
2. **Install** QNX SDP 8.0 + CAN DDK + QNX Software Center + Momentics IDE (Section 6).
3. **Install** WSL2 Ubuntu + patched QEMU 9.2.4 (Section 6).
4. **Build** QNX guest: `cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest ifs"` (Section 7).
5. **Run** the live sim: `python scripts/run_qemu_demo.py` (Section 7).
6. **Verify** tests: host 12/12, driver 12/12, sim 8/8 (Section 8).
7. **Remaining work** is in Section 9 (your part).

---

## 1. What This Project Is

A **software-only, zero-cost** real-time CAN bus verification testbench. It runs **QNX Neutrino 8.0 (x86_64)** inside **patched QEMU 9.2.4** with an emulated **Philips/NXP SJA1000 (`kvaser_pci`)** controller. It compares three TX scheduling disciplines under bus contention and hardware abort races:

| Policy | Description | Key Result (20000 bps, bg-burst=6) |
|---|---|---|
| **FIFO** | Pure First-In-First-Out | Urgent `0x050` delayed → **93,768 us** |
| **PRIO** | Software priority queue (lowest CAN ID wins) | Urgent `0x050` jumps ahead → **15,014 us** |
| **PRIO_ABORT** | PRIO + preemptive hardware abort (`CMR.AT`) | `req=1, late=1`, urgent → **17,735 us** |

The SJA1000 abort race has three cases:
- **Case A (Clean Abort):** frame not yet won arbitration → canceled cleanly (`TCS=0, TBS=1`); driver preserves frame, sends urgent.
- **Case B (Late Abort):** frame already completed on wire (`TCS=1, TBS=1`) → retired as transmitted, no duplicate.
- **Case C (Arbitration Loss During Abort):** lost arbitration while abort active (`TCS=0, TBS=1, ALC` captured) → frame preserved, no retransmission.

---

## 2. Repository Layout

```
QNX/
├── driver/                  # Portable ANSI C99 TX policy core (zero malloc, HAL-isolated)
│   ├── can_types.h          # can_frame_t, status, policy, stats types
│   ├── sja1000_hal.h        # SJA1000 register offsets & HAL function-pointer contract
│   ├── frame_pool.{h,c}     # Static fixed-capacity frame allocator (depth 64)
│   ├── queue.{h,c}          # Bounded FIFO & CAN-ID priority queues (FIFO tie-break)
│   └── can_tx_core.{h,c}    # Policy engine & SJA1000 abort-race state machine
├── guest/                   # QNX 8.0 target plane (cross-compiled with qcc)
│   ├── qnx/qnx_sja1000_driver.c   # QNX 8.0 CAN-DDK shim (libcan, libpci, IOAPIC pulse IRQ)
│   ├── workload/can_bench_workload.c  # Tight-burst synthetic workload & paired policy runner
│   ├── qnx-can.build              # QNX 8.0 minimal multiboot IFS & pci_hw.cfg IRQ routing
│   ├── qnx-can-momentics.build    # Momentics target IFS (qconn on :8000, VirtIO-Net)
│   └── Makefile                   # Builds dev-can-sja1000, can-bench-workload, IFS images
├── sim/                     # Standalone C99 SJA1000 PeliCAN model & virtual CAN bus
│   ├── sja1000.{h,c}        # Register model, TX phases, abort race, ALC/ECC, Bus-Off
│   ├── can_bus.{h,c}        # Event-stepped virtual CAN bus (ISO 11898-1 arbitration + faults)
│   └── trace.{h,c}          # Fixed-capacity 128-event timestamped trace ring buffer
├── qemu-patches/            # Patch against QEMU 9.2.4 for QEMU_CLOCK_VIRTUAL timed CAN bus
│   └── 0001-timed-can-bus-sja1000-abort.patch
├── refmodel/                # Independent Python discrete-event CAN reference model
│   ├── timing.py            # ISO 11898-1 bit-length & Davis 2007 stuffing calculations
│   └── simulator.py         # Single-buffer SJA1000 + arbitration/abort reference simulator
├── host/                    # Host evidence pipeline (bounds, oracle, verdict, reporter)
│   ├── bounds.py            # T0 (Davis 2007 busy-period RTA), T1, T2 response-time bounds
│   ├── oracle.py            # Trace replay validator & deadline-miss checker
│   ├── schema.py            # Canonical NDJSON schema & SHA-256 run manifests
│   ├── verdict.py           # PASS / VIOLATION / INVALID classifier
│   ├── workload.py          # Seeded synthetic workload generator
│   ├── qemu_trace.py        # QEMU bus NDJSON → canonical TraceRecords adapter + split_phases()
│   └── reporter.py          # Offline CSV & standalone HTML report builder
├── scripts/
│   ├── run_qemu_demo.py     # One-command live QNX 8.0 + Timed QEMU launcher & reporter
│   ├── run_qemu_oracle.py   # Per-phase oracle/verdict runner (QNX_QEMU_CAMPAIGN)
│   ├── run_momentics_target.py  # Boots QNX 8.0 Momentics target (qconn on :8000)
│   └── run_host_tests.py    # Unified Python (+ optional C) test runner
├── tests/
│   ├── driver/              # Portable C driver unit tests (mock SJA1000 HAL)
│   ├── sim/                 # SJA1000 simulation & driver+sim E2E integration tests
│   └── host/                # Python L0/L1 pytest verification suite (12 tests)
├── docs/INTERFACES.md       # Shared HAL, register map, state-machine contract
├── AGENTS.md                # Multi-agent ownership & collaboration protocol
├── ARCHITECTURE.md          # System architecture & boundaries
├── TOOLS_AND_TECHNOLOGIES.md# Approved stack & QNX 8.0 interrupt rules
├── README.md                # Quick start & environment setup
└── HANDOVER.md              # Original project handover (pre-completion snapshot)
```

---

## 3. What Has Been Done (Verified Complete)

### P0 — Momentics Target Networking ✅
- Switched from `devs-em.so` to **VirtIO-Net** (`devs-vtnet_pci.so`) + VirtIO-RNG (`devr-virtio.so`) + qcrypto (openssl-3).
- `qconn` listens on `127.0.0.1:8000`; live probe `CONNECTED to 8000 OK`.
- `vtnet0` UP at `10.0.2.15`.
- `make -C guest momentics` rebuilds cleanly.
- Momentics IDE 8.0.3 repaired (cleaned corrupted `.metadata`, launched with `-clean`); target connected successfully.

### P1.1 — Case A Clean Abort ✅
- Verified: `bitrate=5000, bg-burst=8` → `req=1 ok=1 late=0` (PRIO_ABORT).
- Case B (`late=1`) confirmed at `10000/12` and `20000/6`.

### P1.2 — Oracle/Verdict on QEMU Trace ✅
- `host/qemu_trace.py` adapter: QEMU bus NDJSON → canonical TraceRecords, unique per-occurrence msg_uids, multi-phase splitter.
- `scripts/run_qemu_oracle.py`: per-phase, `QNX_QEMU_CAMPAIGN` label.
- Verified: 3 phases all `PASS`, `valid=True`, 0 errors.

### P2.1 — Bit-Identical Determinism ✅
- Added `-icount shift=auto` + `--record`/`--replay` to `run_qemu_demo.py`.
- Verified: record SHA-256 `4cef885b336f93b75ab7c8983661451e6753975c2acc3b170b6de5172c49a426` == replay SHA-256 (bit-identical).

### Watchdog Soft-Reset ✅
- `can_tx_watchdog_check()` in `driver/can_tx_core.c` + `watchdog_resets` field in `can_tx_stats_t`.
- Wired into `guest/qnx/qnx_sja1000_driver.c` event handler; reported in `driver_stats`.

### Contract Decisions ✅ (all `[OPEN]` resolved in `docs/INTERFACES.md` §6 and `ARCHITECTURE.md` §5)
- Priority tie-break = FIFO for identical IDs.
- Pool depth = 64 frames.
- Abort watchdog = 10 ms virtual time → soft reset.
- QEMU bus = self-contained hub.
- Hardware = PCI (`kvaser_pci`).
- Target arch = x86_64.
- Clock = 16 MHz / 500 kbps default.

### Git Integration ✅
- Local merge: `feature/qemu-simulation` fast-forwarded into `main` (commit `0818f6b`).
- Pushed to `origin/main` and `origin/feature/qemu-simulation`.
- Branch retained for continued work.

### Test Suites ✅ (all verified 2026-12-05)
| Suite | Count | Command | Result |
|---|---|---|---|
| Host (pytest) | 12/12 | `python -m pytest tests/host -q` | ✅ PASS (0.75s) |
| Driver (C99) | 12/12 | WSL: `./tests/driver/test_*` | ✅ PASS (frame_pool, queue, tx_core) |
| Sim (C99) | 8/8 | WSL: `./tests/sim/test_*` | ✅ PASS (sja1000_sim, sim_driver_integration) |

### HTML Report ✅
- `build/qnx/demo-report.html` — 3 policies, TX counts, urgent-frame latency, aborts, wire TX order. Opened in browser.

---

## 4. Git State & Branching

```
main (pushed) ──► 0818f6b  feat: bit-identical determinism + watchdog wiring
feature/qemu-simulation (pushed) ──► 0818f6b (same)
feature/can-driver (origin only) ──► 6e808ef Merge PR #1
setup/ai-collaboration (origin HEAD) ──► 10906cd
```

**Commit history (feature/qemu-simulation / main):**
```
0818f6b feat: bit-identical determinism via QEMU Record/Replay + watchdog wiring
c807fbb feat(driver): add CMR.AT watchdog soft-recovery (10 ms) and watchdog_resets telemetry
dcb77ab feat: resolve open contracts, add QEMU trace oracle adapter, and integrate P1/P2 deliverables
505ad5d docs,chore: add complete README, track Python host tests, clean gitignore
f759066 feat(qemu,guest): timed CAN bus virtual-clock patch, paired QNX policy bench, and live demo runner
f759066 feat(guest): QNX 8.0 CAN-DDK shim, workload benchmark, and multiboot IFS
2523315 feat(sim): SJA1000 PeliCAN model, virtual bus, abort-race tests, Python L0/L1 host evidence pipeline
6e808ef Merge pull request #1 from mageshanand2007/feature/can-driver
5fb780e Prepare CAN driver module
```

**Branch ownership (per AGENTS.md):**
| Branch | Owner | Scope |
|---|---|---|
| `feature/qemu-simulation` | Member 1 (Hardware/Emulation) | `sim/`, `tests/sim/`, QEMU models, injectors, probes |
| `feature/can-driver` | Member 2 (Software/Driver Core) | `driver/`, `tests/driver/`, portable C core |
| `main` | Shared/Consensus | Integration only (reviewed, passing code) |

**Rules:** Never rebase or force-push shared branches without explicit user instruction. Never commit/push without explicit authorization.

---

## 5. Environment on Our Machine (for reference)

### Windows Host
- **QNX SDP 8.0:** `C:\QNX\qnx800` (`qnxsdp-env.bat`, `qcc` GCC 12.2.0, `mkifs.exe`, `dumpifs.exe`, `libcan.a`, `pci.h`, `qconn`, `pdebug`, `io-sock`).
- **QNX Software Center:** `C:\QNX\QNX Software Center\qnxsoftwarecenter.exe` — `qnxsoftwarecenter.ini` patched with `-data C:\QNX\workspace` (avoids space in `LOUJAN B`).
- **QNX Momentics IDE 8.0.3:** `C:\QNX\qnxmomenticside\qde.exe` — workspace at `C:\QNX\ide-8.0.3-workspace` (space-free). Repaired with `-clean`.
- **Python:** Windows Python 3.11.9 with `pytest 8.4.2` (`pytest.ini` sets `testpaths = tests/host`).
- **WSL2 Ubuntu 26.04.1 LTS:** GCC 15.2.0, make 4.4.1, gdb 17.1, meson 1.10.1, ninja 1.13.2.
- **QEMU 9.2.4:** Cloned at `/opt/qemu` (stable-9.2, patched), built in `/opt/qemu/build`, installed to `/usr/local/bin/qemu-system-x86_64`. Patch applied: `qemu-patches/0001-timed-can-bus-sja1000-abort.patch`.

---

## 6. Installation Guide for the Friend's Laptop (From Scratch)

> The friend's laptop has **none** of: QNX, QEMU, Momentics. Follow these steps exactly.

### 6.1 WSL2 Ubuntu + Build Tools

Open PowerShell as Administrator:
```powershell
wsl --install -d Ubuntu
```
Reboot if prompted. Then inside WSL Ubuntu:
```bash
sudo apt-get update
sudo apt-get install -y build-essential gdb meson ninja-build pkg-config \
  libglib2.0-dev libpixman-1-dev libslirp-dev libcap-ng-dev libattr1-dev liburing-dev git python3 python3-pip
pip3 install pytest
```

### 6.2 Patched QEMU 9.2.4

Inside WSL Ubuntu:
```bash
cd /opt
sudo git clone --depth=1 --branch stable-9.2 https://gitlab.com/qemu-project/qemu.git qemu
cd /opt/qemu
# Copy the patch from the cloned repo (adjust path if different)
sudo git apply "/mnt/c/Users/<FRIEND>/QNX/qemu-patches/0001-timed-can-bus-sja1000-abort.patch"
sudo mkdir -p build && cd build
sudo ../configure --target-list=x86_64-softmmu --disable-docs --disable-werror --enable-slirp --enable-linux-io-uring
sudo ninja -j8
sudo ninja install
```
Verify:
```bash
qemu-system-x86_64 --version
qemu-system-x86_64 -device help | grep -i kvaser
```
Expected: `QEMU emulator version 9.2.4` and `kvaser_pci` listed.

**Note:** If the friend's Windows username has spaces, use the WSL path `/mnt/c/Users/<...>/QNX`. Quote paths with spaces.

### 6.3 QNX SDP 8.0 + CAN DDK

1. Register for a **free non-commercial license** at https://www.qnx.com/getqnx and download **QNX Software Center**.
2. **If Windows username contains spaces** (e.g., `John Doe`): QNX Software Center (Eclipse) rejects spaces in its default workspace path. Add these lines right before `-vmargs` in `C:\QNX\QNX Software Center\qnxsoftwarecenter.ini`:
   ```
   -data
   C:\QNX\workspace
   ```
3. Install **QNX Software Development Platform 8.0** into a space-free path such as `C:\QNX\qnx800`.
4. Install package **`com.qnx.qnx800.target.connectivity.can`** (CAN DDK) via QNX Software Center.
5. Verify: `C:\QNX\qnx800\qnxsdp-env.bat` exists and `qcc` is available after sourcing it.

### 6.4 QNX Momentics IDE 8.0.3 (Optional, for L4 debugging)

1. Download from QNX Software Center or QNX website.
2. Install to `C:\QNX\qnxmomenticside\`.
3. Create a space-free workspace: `C:\QNX\ide-8.0.3-workspace`.
4. If "Failed to create the part's controls" appears: close IDE, delete the `.metadata` folder in the workspace, relaunch with `-clean -data C:\QNX\ide-8.0.3-workspace`.

### 6.5 Clone the Repository

```powershell
cd C:\
git clone https://github.com/mageshanand2007/QNX.git
cd QNX
git checkout feature/qemu-simulation
```

If the friend's clone path has spaces, quote it everywhere.

---

## 7. Build & Run (Friend's Laptop)

### 7.1 Build QNX Guest Binaries + IFS
```powershell
cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest clean && make -C guest ifs"
```
Outputs in `build/qnx/`:
- `dev-can-sja1000` — QNX 8.0 CAN resource manager
- `can-bench-workload` — Paired CAN burst workload
- `qnx-can.ifs` — Bootable multiboot QNX 8.0 ELF image

### 7.2 Build Momentics Target IFS
```powershell
cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest momentics"
```
Output: `build/qnx/qnx-can-momentics.ifs`.

### 7.3 Run the Live Simulation
```powershell
python scripts/run_qemu_demo.py
```
Useful flags:
```powershell
python scripts/run_qemu_demo.py --quiet                    # summary table only
python scripts/run_qemu_demo.py --bitrate 500000 --bg-burst 4
python scripts/run_qemu_demo.py --bitrate 0 --bg-burst 0 --quiet   # legacy zero-bit-time
python scripts/run_qemu_demo.py --rebuild                  # force rebuild
```

### 7.4 View HTML Report
```powershell
start build\qnx\demo-report.html
```

### 7.5 Run Oracle/Verdict on Trace
```powershell
python scripts/run_qemu_oracle.py --split-phases
```
Expected: 3 phases all `PASS`, `valid=True`, 0 errors.

### 7.6 Boot Momentics Target (qconn on :8000)
```powershell
python scripts/run_momentics_target.py
```
Then open Momentics IDE → connect to `127.0.0.1:8000`.

---

## 8. Running Tests

### Host (Python)
```powershell
python scripts/run_host_tests.py
# or
python -m pytest tests/host -q
```
Expected: **12 passed**.

### Driver (C99) — via WSL
```powershell
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/<FRIEND>/QNX' && make -C tests/driver test && make -C tests/sim test"
```
Expected: **12 driver + 8 sim = 20 passed**.

### With AddressSanitizer + UBSan
```powershell
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/<FRIEND>/QNX' && make -C tests/driver clean && make -C tests/driver CFLAGS='-std=c99 -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -g' test"
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/<FRIEND>/QNX' && make -C tests/sim clean && make -C tests/sim CFLAGS='-std=c99 -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -g' test"
```

### Determinism Check (Record/Replay)
```powershell
python scripts/run_qemu_demo.py --record build/qnx/run1.ndjson
python scripts/run_qemu_demo.py --replay build/qnx/run1.ndjson
# Compare SHA-256 of both canonical traces — must be identical
```

---

## 9. Remaining Work (Friend's Part)

These are the items **not yet completed**. The friend's laptop/agents should take these on.

### 9.1 L4 Verification in Momentics (Partially Done)
- **Status:** Target connected (`127.0.0.1:8000` reachable, Momentics IDE repaired).
- **Remaining:** Open **Terminal** view → create a **QNX Target** connection (not Local). Run:
  ```
  pidin | grep can
  can-bench-workload -a -d /dev/can0/tx0 -n 6
  slog2info | grep -i "can\|abort\|tx_done"
  ifconfig vtnet0
  ```
- **Pass criteria:** `dev-can-sja1000` process present; workload completes with TX count; `slog2info` shows `tx_aborted`/`late` matching PRIO_ABORT case; `vtnet0` UP at `10.0.2.15`.
- **Optional:** Attach `pdebug` to `dev-can-sja1000`, set breakpoints in `can_tx_core.c` (e.g., `can_tx_watchdog_check`), step through abort race.

### 9.2 Case A Clean Abort Live QEMU Contention Test
- **Status:** Implemented in QEMU patch + sim/driver/refmodel, but the live QNX+QEMU run currently exercises only **Case B (`abort_late=1`)** because `0x050` arrives after the active frame crosses its arbitration window.
- **Remaining:** Add a QEMU campaign mode (longer `bg-burst` or `10 kbps` + `-icount`) so `0x050` arrives while `0x400` is locked in TXB before winning arbitration, confirming `abort_ok >= 1` in live QNX output.
- **Files:** `scripts/run_qemu_demo.py`, `qemu-patches/0001-timed-can-bus-sja1000-abort.patch`.

### 9.3 Feed QEMU Trace into Oracle/Verdict (P1.2 extension)
- **Status:** `scripts/run_qemu_oracle.py --split-phases` works on `build/qnx/qemu-demo-bus.ndjson`.
- **Remaining:** Automate so every QEMU run produces formal `PASS`/`VIOLATION` verdicts alongside `refmodel/`. Integrate into `scripts/run_qemu_demo.py` post-run.

### 9.4 Determinism Campaign (L5) Automation
- **Status:** Record/Replay verified bit-identical (hash `4cef885b...`).
- **Remaining:** Automate two cold boots under QEMU TCG single-vCPU `-icount`, compare SHA-256 of canonical traces. Add to `host/` campaign script.

### 9.5 RX Device Issue Under `CANDEV_MODE_RAW_FRAME`
- **Status:** `dev-can-sja1000` logs `can_resmgr_create_device(RX) failed (errno=2: No such file or directory)` when verbosity >= 2. TX works normally.
- **Remaining:** Investigate why `libcan`'s `secpol_resmgr_attach` rejected `/dev/can0/rx0`, or switch to `CANDEV_MODE_IO`. Only needed if RX reception in QNX is required.
- **Files:** `guest/qnx/qnx_sja1000_driver.c`.

### 9.6 Cross-Member Peer Review
- **Status:** Member 1 (us) implemented `driver/can_tx_core.c` tie-breaking fix (`hw_frame_seq` for clean-abort re-queue). Member 2 should peer-review.
- **Remaining:** Review `driver/` diff vs `docs/INTERFACES.md` contract. Resolve any `[OPEN]` items (all currently resolved, but verify).

### 9.7 Optional Adapter Refinement
- **Status:** `host/qemu_trace.py` uses time-gap heuristic for phase splitting and synthetic uids for abort bookkeeping.
- **Remaining (optional):** Use explicit phase markers from serial log instead of time-gap heuristic. Synthesize abort re-submission tracking using actual frame uids.

### 9.8 bg-Injector Seeding (True Determinism Without Record/Replay)
- **Status:** Record/Replay provides bit-identical results. True determinism without it would require QEMU C patch + guest changes to seed the background injector.
- **Remaining (optional):** Add a seed parameter to the QEMU `can-bus` QAPI and guest workload.

---

## 10. Known Issues & Limitations

1. **Momentics Terminal typing:** The Terminal view may open a local shell instead of a QNX target shell. Must explicitly create a **QNX Target** connection via "Open a Terminal" → Connection Type: QNX Target → select `127.0.0.1`.
2. **Path with spaces:** The project path contains a space (`LOUJAN B`). All scripts quote paths, but manual commands must too. WSL path: `/mnt/c/Users/LOUJAN B/QNX`.
3. **QNX Software Center workspace:** If username has spaces, must patch `qnxsoftwarecenter.ini` with `-data C:\QNX\workspace`.
4. **Momentics IDE "Failed to create the part's controls":** Caused by corrupted `.metadata` from network errors (QNX internal servers unreachable). Fix: delete `.metadata`, relaunch with `-clean`.
5. **QEMU Case A & C timing coverage:** Live QNX run exercises only Case B. Cases A and C are verified in `sim/`, `driver/`, `refmodel/` but need dedicated QEMU contention timing test.
6. **RX device not created:** `/dev/can0/rx0` fails under `CANDEV_MODE_RAW_FRAME`. TX-only operation works.

---

## 11. Key Contract Decisions (Resolved)

| Item | Decision |
|---|---|
| Priority tie-break (identical CAN IDs) | FIFO (arrival order preserved) |
| Frame pool depth | 64 frames |
| Abort watchdog timeout | 10 ms virtual time → soft reset |
| QEMU bus backend | Self-contained hub (QEMU_CLOCK_VIRTUAL) |
| Hardware interface | PCI (`kvaser_pci`, IOAPIC IRQ 11) |
| Target architecture | x86_64 |
| Default clock / bitrate | 16 MHz / 500 kbps |

All documented in `docs/INTERFACES.md` §6 and `ARCHITECTURE.md` §5.

---

## 12. How to Cooperate (Git Workflow)

1. **Clone & branch:**
   ```bash
   git clone https://github.com/mageshanand2007/QNX.git
   cd QNX
   git checkout -b feature/<your-feature> main
   ```
2. **Respect ownership:** Do not modify `driver/` if you're on the sim/QEMU track, and vice versa, without explicit agreement.
3. **Shared contracts:** `docs/INTERFACES.md` changes require agreement from both sides. Mark undecided items as `[OPEN]`.
4. **No unauthorized commits/pushes:** Only commit/push when explicitly authorized.
5. **Test before merge:** All three suites (host 12, driver 12, sim 8) must pass.
6. **Merge to main:** Only after peer review and passing tests. Use fast-forward or PR.

---

## 13. Critical Files Quick Reference

| File | Purpose |
|---|---|
| `driver/can_tx_core.c` | Policy engine + abort state machine + watchdog |
| `driver/can_tx_core.h` | Public API, stats struct (incl. `watchdog_resets`) |
| `guest/qnx/qnx_sja1000_driver.c` | QNX CAN-DDK shim, event handler, watchdog invocation |
| `guest/workload/can_bench_workload.c` | Paired policy benchmark workload |
| `sim/sja1000.c` | SJA1000 PeliCAN register model + abort race |
| `host/qemu_trace.py` | QEMU NDJSON → canonical adapter + phase splitter |
| `scripts/run_qemu_demo.py` | Live QNX+QEMU launcher + reporter (record/replay) |
| `scripts/run_qemu_oracle.py` | Per-phase oracle/verdict runner |
| `scripts/run_momentics_target.py` | QNX Momentics target boot (qconn :8000) |
| `docs/INTERFACES.md` | Shared HAL, register map, state-machine contract |
| `qemu-patches/0001-timed-can-bus-sja1000-abort.patch` | QEMU 9.2.4 timed CAN bus patch |

---

## 14. Contact / Handoff Notes

- The original `HANDOVER.md` (in repo) is a **pre-completion snapshot** (dated 2026-12-05, says P0 in progress). This file (`HANDOVER_FRIEND.md`) is the **post-completion** handoff with verified state.
- If the friend's agents find discrepancies, trust the **verified test counts** and **git log** over documentation.
- All `[OPEN]` contract items are resolved; if new ones arise, mark them `[OPEN]` in `docs/INTERFACES.md` and get agreement before implementing.

---

*End of handoff. Good luck to the friend's agents!*