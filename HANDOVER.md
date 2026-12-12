# HANDOVER — Timed CAN Bus for QNX 8.0 (SJA1000 + patched QEMU)

> **Last updated:** 2026-12-12
> **Workspace (this machine):** `C:\Users\LOUJAN B\QNX` · WSL path `/mnt/c/Users/LOUJAN B/QNX`
> **Active branch:** `feature/qemu-simulation`
> **Remote:** `https://github.com/mageshanand2007/QNX.git` (`origin`)
> **Other branches on origin:** `main`, `feature/can-driver`, `setup/ai-collaboration`
> Run `git log --oneline -8` for the current tip; this file travels with the commits.

This is the single handover document for the project. It records what the
system is, what was built and measured, how to run every part of it, and what
is still open. It replaces the earlier `HANDOVER.md` snapshot and the
`HANDOVER_FRIEND.md` onboarding note.

---

## 1. What the project is

A **software-only, zero-cost real-time CAN transmit testbench**. QNX
Neutrino 8.0 (x86_64) runs inside **patched QEMU 9.2.4** with an emulated
**Philips/NXP SJA1000** controller (`kvaser_pci`) on a **timed virtual CAN
bus** implemented in the QEMU patch. The guest driver (QNX CAN-DDK shim) and a
portable C99 TX core compare three transmit scheduling disciplines under bus
contention and the SJA1000 hardware abort race:

| Policy | Behaviour |
|---|---|
| `FIFO` | strict arrival order |
| `PRIO` | software priority queue, lowest CAN ID first, FIFO tie-break |
| `PRIO_ABORT` | `PRIO` + preemptive `CMR.AT` abort of the in-flight frame |

The abort race has three outcomes:

- **Case A (clean abort):** the frame has not won arbitration; it is withdrawn
  cleanly (`TCS=0, TBS=1`) and preserved in the queue.
- **Case B (late abort):** the frame already won arbitration / finished;
  `TCS=1`, it is retired as transmitted exactly once.
- **Case C (arbitration loss during abort):** the frame loses arbitration while
  an abort is active; `TCS=0, TBS=1`, `ALC` captured, no retransmission.

Two presentations are shipped on top of the same data layer:

- **Workbench** (`scripts/can_scope.py`): a local HTTP server on
  `http://127.0.0.1:8766/` with a logic-analyser canvas, register pane, policy
  pane, abort evidence and verification checks, fed incrementally from the
  trace on disk.
- **Offline report** (`scripts/build_report.py`): one self-contained HTML file
  (`build/report/can-report-<feed>.html`) with numbered sections, TOC, print
  CSS and an embedded interactive analyser. It needs no server and no network.

Both front ends call the same `Core.assemble(trace, phases, manifest, state)`,
so identical artifacts derive identical metrics by construction.

---

## 2. Architecture and layers

```
 Windows host
 ┌──────────────────────────────────────────────────────────────────────┐
 │ QNX SDP 8.0 (qcc) ──► guest/qnx driver + workload ──► mkifs ──► IFS   │
 │ Python 3.11 ──► scripts/ (launchers, workbench, report, oracle)       │
 └───────────────────────────────┬──────────────────────────────────────┘
                                 │ wsl.exe
 ┌───────────────────────────────▼──────────────────────────────────────┐
 │ WSL2 Ubuntu                                                          │
 │   qemu-system-x86_64 (patched) ── timed CAN bus + SJA1000 model       │
 │   gcc ──► sim/ model + driver/ core tests                             │
 └──────────────────────────────────────────────────────────────────────┘
```

| Layer | Code | Role |
|---|---|---|
| L0/L1 host evidence | `host/`, `refmodel/` | bounds (Davis 2007 RTA), oracle replay, verdict, schema, QEMU trace adapter |
| L2 simulation | `sim/` | portable SJA1000 PeliCAN model, virtual bus, metrics, wire decode |
| L3 driver core | `driver/` | static frame pool, FIFO/priority queues, policy engine, abort state machine, watchdog |
| L4 QNX target | `guest/` | CAN-DDK resource manager, workload, IFS build scripts |
| QEMU model | `qemu-patches/` | timed bus, arbitration, abort, ACK, trace |
| Presentation | `scripts/ui_*.py`, `scripts/scope_ui.py` | shared JS/CSS modules for the workbench and the report |

### Repository layout

```
QNX/
├── driver/                  # Portable ANSI C99 TX policy core (zero malloc, HAL-isolated)
│   ├── can_types.h          # can_frame_t, status, policy, stats types
│   ├── sja1000_hal.h        # SJA1000 register offsets & HAL function-pointer contract
│   ├── frame_pool.{h,c}     # Static fixed-capacity frame allocator (depth 64)
│   ├── queue.{h,c}          # Bounded FIFO & CAN-ID priority queues (FIFO tie-break)
│   └── can_tx_core.{h,c}    # Policy engine, abort-race state machine, 10 ms watchdog
├── guest/                   # QNX 8.0 target plane (cross-compiled with qcc)
│   ├── qnx/qnx_sja1000_driver.c   # CAN-DDK shim (libcan, libpci, IOAPIC pulse IRQ)
│   ├── workload/can_bench_workload.c  # Burst workload, policy phases, -u/-r race controls
│   ├── qnx-can.build             # Demo IFS (CAN bench)
│   ├── qnx-can-momentics.build  # Momentics target IFS (qconn :8000, VirtIO-Net/RNG)
│   └── Makefile                 # Builds driver, workload, both IFS images
├── sim/                     # Standalone C99 SJA1000 PeliCAN model & virtual CAN bus
│   ├── sja1000.{h,c}        # Register model, TX phases, abort race, ALC/ECC, Bus-Off
│   ├── can_bus.{h,c}        # Event-stepped virtual bus (ISO 11898-1 arbitration + faults)
│   ├── metrics.{h,c}        # Latency/jitter/abort-ratio/inversion metrics
│   ├── wire.{h,c}           # CRC-15, exact ISO-stuffed wire length
│   └── trace.{h,c}          # Fixed-capacity timestamped trace ring buffer
├── qemu-patches/
│   └── 0001-timed-can-bus-sja1000-abort.patch   # QEMU 9.2.4 timed CAN bus + SJA1000 abort
├── refmodel/                # Independent Python discrete-event CAN reference model
│   ├── timing.py            # ISO 11898-1 bit length & Davis 2007 stuffing
│   └── simulator.py         # Reference simulator + canonical trace event types
├── host/                    # Host evidence pipeline
│   ├── bounds.py            # T0/T1/T2 response-time bounds
│   ├── oracle.py            # Replay validator & latency decomposition
│   ├── qemu_trace.py        # QEMU NDJSON -> canonical TraceRecords + split_phases()
│   ├── schema.py            # Canonical NDJSON schema & SHA-256 helpers
│   ├── verdict.py           # PASS / VIOLATION / INVALID classifier
│   ├── workload.py          # Seeded synthetic workload generator
│   └── reporter.py          # Offline CSV & standalone HTML report builder
├── scripts/
│   ├── run_qemu_demo.py     # One-command QNX+QEMU launcher, manifest writer, phase reporter
│   ├── can_scope.py         # Local workbench server (incremental feed, run state)
│   ├── build_report.py      # Standalone offline report
│   ├── run_qemu_oracle.py   # QEMU capture -> oracle/verdict (whole run or --split-phases)
│   ├── run_manifest.py      # Run identity, artifact digests, state & determinism helpers
│   ├── run_momentics_target.py  # Boot the Momentics target (qconn :8000), --check/--open-ide
│   ├── run_sim_view.py      # C sim scenario -> HTML timeline
│   ├── check_determinism.py # Cold-boot vs record/replay determinism checker
│   ├── scope_ui.py          # Aggregates the shared UI modules
│   ├── ui_tokens.py         # Light design system + print CSS
│   ├── ui_core.py           # Shared data layer: ingest, reconstruct, derive, check
│   ├── ui_analyser.py       # Logic-analyser canvas engine
│   ├── ui_sections.py       # Shared section renderers
│   ├── ui_report.py         # Numbered report sections
│   ├── ui_boot.py           # Workbench polling boot / report snapshot boot
│   └── run_host_tests.py    # Unified Python (+ optional C) test runner
├── tests/
│   ├── driver/              # Portable C driver unit tests (mock SJA1000 HAL)
│   ├── sim/                 # SJA1000 model & driver+sim E2E integration tests
│   └── host/                # pytest suite (host evidence + presentation + QEMU oracle)
├── docs/INTERFACES.md       # Shared HAL, register map, state-machine contract
├── ARCHITECTURE.md          # System architecture & boundaries
├── AGENTS.md                # Multi-agent ownership & collaboration protocol
├── TOOLS_AND_TECHNOLOGIES.md# Approved stack & QNX 8.0 interrupt rules
├── README.md                # Quick start & environment setup
├── Makefile                 # demo / dashboard / report / sim / test shortcuts
└── HANDOVER.md              # This document
```

Build outputs live under `build/` (git-ignored): `build/qnx/` for the QNX
binaries, IFS images, trace, phases and run manifest; `build/sim/` for the C
model; `build/report/` for the standalone reports; `build/qnx/determinism/` for
the replay campaign.

---

## 3. What was built and measured

Everything below was run on this machine; the numbers are the real outputs.

### 3.1 QEMU timed bus and SJA1000 model (`qemu-patches/`)

- `QEMU_CLOCK_VIRTUAL`-based bus rounds with ISO 11898-1 arbitration between the
  DUT and a scripted background station (`bg-burst` frames, IDs `0x300+`).
- Real wire timing: `tx_end_ns` from the exact ISO-stuffed length, SOF at
  `frame_start_ns`; ACK counted from modelled receivers (`ack=0` when no peer).
- `CMR.AT` abort handling with the three outcomes (`abort_clean_queued`,
  `abort_clean_arb`, `abort_late`), arbitration-loss capture, and a timestamped
  NDJSON trace (line-buffered, so it can be watched live).
- Measured frame spans match `wire_bits × bit_time` exactly:
  sim 113 bits × 2000 ns = 226 000 ns; QEMU background frame 123 bits × 50 000 ns
  = 6 150 000 ns; current QEMU run: max deviation **0 ns over 34 frames**.
- The QNX guest registers are named per feed (`0x06/0x07/0x08` for the QNX
  driver's BTR0/BTR1/OCR vs `0x05/0x06/0x07` in PeliCAN).

### 3.2 QNX guest driver and workload (`guest/`)

- `dev-can-sja1000`: CAN-DDK resource manager using `can_resmgr_attach_intr()`,
  PCI IRQ 11 via IOAPIC pulses; TX works on `/dev/can0/tx0`.
- `can-bench-workload`: tight burst of `0x400..0x405` plus urgent `0x050` per
  phase, `-a` runs FIFO → PRIO → PRIO_ABORT, `-n` burst size, `-u N` submits the
  urgent frame after the Nth low frame, `-r` runs one dedicated `ABORT_RACE`
  probe with fresh background contention.
- The paired run now covers **Case B live** (`PRIO_ABORT: req=1, late=1`) and
  the `ABORT_RACE` probe covers **Case A live** (`req=1, ok=1, late=0`, trace
  `abort_clean_queued`). Last canonical run (`--icount-shift 7`):
  `ABORT_RACE 7/7, 27 929 µs; FIFO 94 094 µs; PRIO 29 125 µs;
  PRIO_ABORT 29 937 µs (req=1 ok=0 late=1)`.

### 3.3 Driver core and C model

- `driver/`: static pool (no malloc), bounded FIFO and priority queues,
  `PRIO+ABORT` state machine, abort-race resolution, 10 ms watchdog soft reset.
- `sim/`: full PeliCAN register model, TX phases, ALC/ECC, Bus-Off, fault
  injection, metrics, CRC-15/wire decode, physical bit clock.
- CRC-15/CAN (poly `0x4599`, init 0, MSB-first, no reflection/final XOR) is
  anchored by the catalogue check value `0x059E` for ASCII `"123456789"`.

### 3.4 Host evidence pipeline (`host/`)

- Bounds (Davis 2007 busy-period RTA), oracle replay with per-message response
  times, PASS/VIOLATION/INVALID verdict.
- `host/qemu_trace.py` converts the QEMU bus NDJSON to canonical records with
  documented normalisation: DUT events only; a re-dispatch after a clean abort
  or arbitration loss folds into the same submission; abort outcomes are
  attributed to the frame they resolved; a late abort is not terminal.
- `scripts/run_qemu_oracle.py` on the current capture: **whole run PASS**
  (`valid=True`, 0 errors, 491 QEMU events → 57 canonical records,
  canonical SHA-256 `9ae8e86f125cdfa6…`, urgent response 9 420 789 ns) and
  **all three phases PASS** with `--split-phases`.

### 3.5 Run identity (`scripts/run_manifest.py`)

Per execution, `build/qnx/run.json` (and `build/sim/run.json`) records:
`run_id` (e.g. `qemu-20261211T051145Z-e48dad`), lifecycle/status, configuration,
the command line, artifact sizes/mtimes/SHA-256, and timings. The phase sidecar
carries the same `run_id`. Consequences:

- the workbench reports `phase-pairing PASS` only when both ids match, and
  `NOT AVAILABLE` when either side has no id;
- replacing the trace flips `trace_matches_manifest` to false and the page marks
  the run `stale`;
- the server answers `409` (with the new run id) when a client asks for bytes of
  a run that no longer exists, so two runs are never spliced.

### 3.6 Workbench and report (`scripts/ui_*.py`)

- Light instrument design (`#F5F5F4` background, white workspace, `#171717`
  text, `#E5E5E5` borders), sans + monospace, compact sidebar, large workspace,
  desktop-first (checked at 1920×1080, 1440×900, 1366×768).
- Canvas engine preserved: bit-level decode, zoom/pan/fit/follow, A/B cursors.
- Workbench polls state every 450 ms and appends only unseen trace bytes
  (`/api/trace?offset=N&run=<id>`). Measured during a real run: trace grew
  2 998 B → 30 549 B → 33 762 B while requests were `offset=0` (13 137 B),
  `offset=13137` (17 412 B), `offset=30549` (3 213 B). Pause is view-only.
- Report embeds trace, phases, manifest and state as one JSON payload and
  renders from `file://` in Edge with no console errors; print media hides the
  canvas/nav and keeps all tables.
- Verification on the latest QEMU capture: **10 of 10 data checks PASS**
  (34/34 wire facts, 34/34 decode matches, 34/34 ACK dominant, 0 ns max timing
  deviation, abort-trace PASS, phase pairing PASS, artifact digest PASS). The
  determinism campaign separately reports byte equality **FAIL** across cold
  boots (see §6).
- Workbench/report equivalence was proven by hashing the derived metrics:
  report and workbench produced the identical SHA-256 `85b9a1d0…` for the same
  run.

### 3.7 Momentics target

- `guest/qnx-can-momentics.build` boots `io-sock` on VirtIO-Net, brings up
  `vtnet0` at 10.0.2.15, starts `qconn`.
- Verified: TCP port 8000 reachable from both WSL and Windows
  (`scripts/run_momentics_target.py --check` exits 0 and leaves no QEMU
  running). `--open-ide` launches `C:\QNX\qnxmomenticside\qde.exe`.
- QEMU needs `-netdev user,id=net0,hostfwd=tcp::8000-:8000 -device
  virtio-net-pci,netdev=net0` (the launcher adds it).

### 3.8 Test suites (latest runs)

| Suite | Command | Result |
|---|---|---|
| Host pytest | `python -m pytest -q` | **31 passed** |
| Driver C99 | `make -C tests/driver test` (WSL) | all tests PASS |
| Sim C99 | `make -C tests/sim test` (WSL) | all tests PASS |

The driver and sim suites also build clean with
`-fsanitize=address,undefined`.

### 3.9 Determinism campaign

- **Record/replay** (`--mode replay --icount-shift 7`): event sequence, DUT wire
  order and exact SHA-256 all match; 364 events, drift 0 ns. This is the
  canonical determinism artifact.
- **Independent cold boots** (`--runs 2 --icount-shift 7`): sequence and DUT
  wire order match, exact bytes differ (timestamps drift with host load; last
  measured 2 693 541 ns). Byte equality across cold boots is not claimed.

---

## 4. How to run everything

Open **PowerShell** in the repository root:

```powershell
cd "C:\Users\LOUJAN B\QNX"
```

### 4.1 Record the QNX + QEMU simulation

```powershell
python scripts/run_qemu_demo.py --quiet              # summary table only
python scripts/run_qemu_demo.py                      # + guest serial log
python scripts/run_qemu_demo.py --quiet --icount-shift 7   # reproducible ordering
python scripts/run_qemu_demo.py --display vnc        # guest screen on localhost:5901
python scripts/run_qemu_demo.py --rebuild            # rebuild QNX binaries + IFS first
python scripts/run_qemu_demo.py --bitrate 500000 --bg-burst 4
```

Outputs: `build/qnx/qemu-demo-bus.ndjson`, `build/qnx/qemu-demo-phases.json`,
`build/qnx/run.json`, `build/qnx/demo-report.html`.

### 4.2 Workbench

```powershell
python scripts/can_scope.py --source qemu        # serve the recorded QNX run
python scripts/can_scope.py --source qemu --live # record while watching
python scripts/can_scope.py --source sim         # deterministic C model (~2 s)
python scripts/can_scope.py --source sim --static --no-open  # snapshot instead of serving
```

URL: **http://127.0.0.1:8766/** (use `--port` to change it, `--no-open` to avoid
opening a browser, `--host` to bind elsewhere). Sections: Run overview, Bus
analyser, Registers, Driver policies, Abort & checks, Run history.

### 4.3 Offline report

```powershell
python scripts/build_report.py --source auto     # newest trace on disk
python scripts/build_report.py --source qemu     # force the QNX feed
python scripts/build_report.py --source sim --open
start build\report\can-report-qemu.html
```

No server or network is used; the file opens from `file://`. Print it (Ctrl+P)
for a paginated PDF.

### 4.4 Oracle and verdict

```powershell
python scripts/run_qemu_oracle.py                 # whole capture
python scripts/run_qemu_oracle.py --split-phases  # per FIFO/PRIO/PRIO_ABORT phase
```

### 4.5 Tests

```powershell
python -m pytest -q
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && make -C tests/driver test && make -C tests/sim test"
```

With sanitizers (WSL):

```bash
make -C tests/driver clean
make -C tests/driver CFLAGS='-std=c99 -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -g' test
make -C tests/sim clean
make -C tests/sim CFLAGS='-std=c99 -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -g' test
```

### 4.6 Determinism

```powershell
python scripts/check_determinism.py --runs 2 --icount-shift 7
python scripts/check_determinism.py --mode replay --icount-shift 7
```

### 4.7 Momentics target

```powershell
python scripts/run_momentics_target.py --check      # boot, probe :8000, shut down
python scripts/run_momentics_target.py --open-ide   # boot target + IDE
```

Connect the IDE to `127.0.0.1:8000`. Stop with Ctrl+C.

### 4.8 C simulation timeline

```powershell
python scripts/run_sim_view.py --open
```

### 4.9 Make shortcuts (WSL/Linux/macOS; inside WSL the Makefile uses `python.exe`)

```bash
make help
make demo         # record a fresh QNX + QEMU run
make dashboard    # workbench for the recorded QEMU run
make report       # offline report from the newest trace
make sim          # C model + workbench
make report-sim   # offline report for the C model trace
make test         # C model + driver + host suites
make clean
```

---

## 5. Setting up a new machine from scratch

1. **WSL2 Ubuntu** (admin PowerShell): `wsl --install -d Ubuntu`, then
   `sudo apt-get update && sudo apt-get install -y build-essential gdb meson ninja-build pkg-config libglib2.0-dev libpixman-1-dev libslirp-dev libcap-ng-dev libattr1-dev liburing-dev git python3 python3-pip`.
2. **Patched QEMU 9.2.4** (in WSL):
   ```bash
   sudo git clone --depth=1 --branch stable-9.2 https://gitlab.com/qemu-project/qemu.git /opt/qemu
   cd /opt/qemu && sudo git apply "/mnt/c/Users/<YOU>/QNX/qemu-patches/0001-timed-can-bus-sja1000-abort.patch"
   sudo mkdir build && cd build
   sudo ../configure --target-list=x86_64-softmmu --disable-docs --disable-werror --enable-slirp --enable-linux-io-uring
   sudo ninja -j8 && sudo ninja install
   qemu-system-x86_64 --version    # 9.2.4
   ```
3. **QNX SDP 8.0 + CAN DDK** from https://www.qnx.com/getqnx (free non-commercial
   licence). Install to a space-free path such as `C:\QNX\qnx800`; install the
   `com.qnx.qnx800.target.connectivity.can` package. If the Windows username has
   a space, patch the QNX Software Center `qnxsoftwarecenter.ini` with
   `-data C:\QNX\workspace`.
4. **Momentics IDE 8.0.3** (optional, for source-level debugging) to
   `C:\QNX\qnxmomenticside`; use a space-free workspace such as
   `C:\QNX\ide-8.0.3-workspace`. If it fails to start, delete the workspace
   `.metadata` and relaunch with `-clean`.
5. **Python 3.11** with `pytest`, and **Node.js** (optional but used by the JS
   tests; set `NODE_BIN` if node is not on PATH).
6. `git clone https://github.com/mageshanand2007/QNX.git && cd QNX && git checkout feature/qemu-simulation`.
7. Build the guest: `cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest ifs"`.

Paths containing spaces work: all scripts quote them, but manual commands
must quote them too.

---

## 6. Current state and open work

The system runs end to end: record → workbench → report → oracle → tests. The
following points are open and are stated here so nobody has to rediscover them.

1. **Case C in a live QEMU capture.** Cases A and B are exercised live. Case C
   is covered by the C model, driver and reference model, but a live capture has
   not shown an abort that loses arbitration. A six-point sweep of urgent
   submission positions (`-u 1..6`, fixed icount) produced
   `abort_clean_queued` every time. Reason: the background station always holds
   the bus ahead of the DUT, and the driver serialises submissions, so `CMR.AT`
   arrives ~4.6 ms after the frame starts, past the ~0.75 ms arbitration
   window. Closing it needs an asynchronous abort path in the driver (or a bus
   model change), not tuning.
2. **Cold-boot byte determinism.** Replay is byte-identical; independent cold
   boots differ in timestamps (last drift 2.69 ms) because of host-load
   dependent virtual time. A fix means locating the residual host-time
   dependency or canonicalising timestamps.
3. **Optional RX device.** Under `CANDEV_MODE_RAW_FRAME`, `dev-can-sja1000`
   logs `can_resmgr_create_device(RX) failed (errno=2)`; TX is unaffected.
   Investigate `libcan`'s `secpol_resmgr_attach` or switch to `CANDEV_MODE_IO`.
4. **Momentics IDE target configuration.** The port is verified; creating the
   target inside the IDE GUI and attaching the debugger is a manual step.
5. **Governance.** Both members should review the `docs/INTERFACES.md`
   `[OPEN]` items (pool depth 32 vs 64, abort watchdog timeout, QEMU bus
   backend), the ECC direction fix and the `hw_frame_seq` tie-break diff before
   merging `feature/qemu-simulation` into `main`.
6. **Phase splitting heuristic.** `split_phases()` cuts at the largest time
   gaps between DUT submissions; the `ABORT_RACE` probe can be attributed to
   the neighbouring FIFO phase. Use the whole-run verdict when that matters.
7. **Browser coverage.** The workbench and report were verified in Brave (via
   CDP) and headless Edge; Chrome/Firefox and a real PDF export were not
   exercised.

---

## 7. Contract decisions

| Item | Decision |
|---|---|
| Priority tie-break for identical CAN IDs | FIFO (arrival order) |
| Frame pool depth | 64 frames |
| Abort watchdog timeout | 10 ms virtual time → soft reset |
| QEMU bus backend | self-contained hub on `QEMU_CLOCK_VIRTUAL` |
| Hardware interface | PCI `kvaser_pci`, IOAPIC IRQ 11 |
| Target architecture | x86_64 |
| Default clock / bitrate | 16 MHz / 500 kbps |

Recorded in `docs/INTERFACES.md` §6 and `ARCHITECTURE.md` §5.

---

## 8. Collaboration and git workflow

- **Branches:** `feature/qemu-simulation` (simulation/QEMU track),
  `feature/can-driver` (portable driver core), `main` (integration only).
- **Ownership (AGENTS.md):** `sim/` and `tests/sim/` belong to Member 1;
  `driver/` and `tests/driver/` to Member 2; `docs/INTERFACES.md` is shared and
  changes need agreement from both.
- **Rules:** never rebase or force-push shared branches without explicit
  instruction; never commit or push without explicit authorization; run all
  suites before proposing a merge.
- **Remote:** `origin https://github.com/mageshanand2007/QNX.git`.

---

## 9. Environment on this machine

- **Windows:** Python 3.11.9, pytest 8.4.2, Node 24.22.3 (nvm install under
  `AppData\Local\Author Software\nvm`), QNX SDP 8.0 at `C:\QNX\qnx800`,
  Momentics IDE 8.0.3 at `C:\QNX\qnxmomenticside\qde.exe`.
- **WSL2 Ubuntu:** GCC 15.2.0, make 4.4.1, gdb 17.1, meson, ninja; patched
  QEMU 9.2.4 built in `/opt/qemu/build` and installed to
  `/usr/local/bin/qemu-system-x86_64`.
- The installed QEMU supports only the `none` and `dbus` display backends; use
  `--display vnc` and connect a VNC viewer to `localhost:5901`.

---

## 10. Critical files quick reference

| File | Purpose |
|---|---|
| `driver/can_tx_core.c` | policy engine, abort state machine, watchdog |
| `driver/can_tx_core.h` | public API and stats struct |
| `guest/qnx/qnx_sja1000_driver.c` | QNX CAN-DDK shim, event handler, watchdog |
| `guest/workload/can_bench_workload.c` | paired benchmark and race probe |
| `sim/sja1000.c` | SJA1000 PeliCAN register model and abort race |
| `sim/can_bus.c` | virtual CAN bus and physical bit clock |
| `qemu-patches/0001-timed-can-bus-sja1000-abort.patch` | QEMU timed bus + abort model |
| `host/qemu_trace.py` | QEMU NDJSON → canonical records + phase splitter |
| `scripts/run_qemu_demo.py` | live QNX+QEMU launcher, manifest and phase reporter |
| `scripts/can_scope.py` | local workbench server |
| `scripts/build_report.py` | standalone offline report |
| `scripts/run_qemu_oracle.py` | oracle/verdict runner for QEMU captures |
| `scripts/run_manifest.py` | run identity, digests, state, determinism |
| `scripts/ui_core.py` | shared data layer used by both front ends |
| `scripts/run_momentics_target.py` | Momentics target boot and port check |
| `docs/INTERFACES.md` | shared HAL, register map, state-machine contract |

---

*End of handover.*
