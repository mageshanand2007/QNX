# Timed CAN Bus for QNX 8.0 (SJA1000 + Patched QEMU)

A local, software-only real-time CAN driver verification and benchmarking testbench running **QNX Neutrino 8.0 (`x86_64`)** inside a **timed QEMU 9.2.4** virtual machine with an emulated **Philips/NXP SJA1000 (`kvaser_pci`)** controller.

The project compares three transmit scheduling disciplines under bus contention and hardware abort races:
1. **`FIFO`** — pure First-In-First-Out baseline (exhibits priority inversion when low-priority bursts occupy the queue).
2. **`PRIO`** — software priority queue (lowest CAN ID wins), waiting for the single SJA1000 TX buffer to clear.
3. **`PRIO_ABORT`** — software priority queue with preemptive hardware abort (`CMR.AT`), resolving the SJA1000 abort race (**Case A** clean abort, **Case B** late abort / completed TX, **Case C** arbitration loss during abort).

---

## Repository Layout

```text
QNX/
├── driver/                  # Portable ANSI C99 TX policy core (zero malloc, HAL-isolated)
│   ├── can_types.h          # Canonical can_frame_t, status, policy, and stats types
│   ├── sja1000_hal.h        # SJA1000 register offsets & HAL function-pointer contract
│   ├── frame_pool.{h,c}     # Static fixed-capacity frame allocator
│   ├── queue.{h,c}          # Bounded FIFO & CAN-ID priority queues (FIFO tie-breaking)
│   └── can_tx_core.{h,c}    # Policy engine & SJA1000 abort-race state machine
├── guest/                   # QNX 8.0 target plane (cross-compiled with qcc)
│   ├── qnx/
│   │   └── qnx_sja1000_driver.c   # QNX 8.0 CAN-DDK shim (libcan, libpci, IOAPIC pulse IRQ)
│   ├── workload/
│   │   └── can_bench_workload.c   # Tight-burst synthetic workload & paired policy runner
│   ├── qnx-can.build              # QNX 8.0 minimal multiboot IFS & pci_hw.cfg IRQ routing
│   └── Makefile                   # Builds dev-can-sja1000, can-bench-workload, qnx-can.ifs
├── sim/                     # Standalone C99 SJA1000 PeliCAN model & virtual CAN bus
│   ├── sja1000.{h,c}        # Register model, TX phases, abort race, ALC/ECC, Bus-Off
│   ├── can_bus.{h,c}        # Event-stepped virtual CAN bus (ISO 11898-1 arbitration + faults)
│   ├── wire.{h,c}           # CRC-15/CAN (poly 0x4599) & exact ISO-stuffed frame length
│   ├── metrics.{h,c}        # Latency, jitter, abort ratio, priority-inversion metrics
│   └── trace.{h,c}          # Fixed-capacity (128-event) timestamped trace ring buffer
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
│   └── reporter.py          # Offline CSV & standalone HTML report builder
├── scripts/
│   ├── run_qemu_demo.py     # One-command live QNX 8.0 + Timed QEMU launcher & reporter
│   ├── run_momentics_target.py # Boots the Momentics target (qconn on 127.0.0.1:8000)
│   ├── run_qemu_oracle.py  # Replays a QNX+QEMU capture through the host oracle/verdict
│   ├── can_scope.py         # Local workbench server (feed, run state, incremental trace)
│   ├── build_report.py      # Standalone offline report from the same shared data layer
│   ├── run_manifest.py      # Run identity, artifact digests, state & determinism helpers
│   ├── scope_ui.py          # Aggregates the shared UI modules for both front ends
│   ├── ui_tokens.py         # Light design system + print CSS
│   ├── ui_core.py           # Shared data layer: ingest, reconstruct, derive, check
│   ├── ui_analyser.py       # Logic-analyser canvas engine (identical in both views)
│   ├── ui_sections.py       # Shared section renderers (workbench + report)
│   ├── ui_report.py         # Numbered report sections (TOC, print-friendly)
│   ├── ui_boot.py           # Workbench polling boot / report snapshot boot
│   ├── run_sim_view.py      # Runs the C sim scenario and renders the HTML timeline
│   ├── check_determinism.py # Cold-boot vs record/replay determinism checker
│   └── run_host_tests.py    # Unified Python (+ optional C) test runner
├── Makefile                 # demo / dashboard / report / sim / test shortcuts
├── tests/
│   ├── driver/              # Portable C driver unit tests (mock SJA1000 HAL)
│   ├── sim/                 # SJA1000 simulation & driver+sim E2E integration tests
│   └── host/                # Python L0/L1 pytest verification suite
├── docs/
│   └── INTERFACES.md        # Shared HAL, register map, and state-machine contract
├── AGENTS.md                # Multi-agent ownership & collaboration protocol
├── ARCHITECTURE.md          # System architecture & boundaries
└── TOOLS_AND_TECHNOLOGIES.md# Approved stack & QNX 8.0 interrupt rules
```

---

## Quick Start: Run & See the Live Simulation (Windows + WSL)

### 1. Open PowerShell in the Repository
```powershell
cd "C:\Users\LOUJAN B\QNX"
```

### 2. Launch the Live QNX 8.0 + QEMU Simulation
```powershell
python scripts/run_qemu_demo.py
```

What happens automatically:
- Boots **QNX Neutrino 8.0** (`build/qnx/qnx-can.ifs`) inside **patched QEMU 9.2.4** (`kvaser_pci` SJA1000 controller on `canbus0`, virtual bitrate `20000` bps, `bg-burst=6` background contention frames).
- Starts `pci-server` (routing `B0:D4:F0` Pin A → **IRQ 11**) and `dev-can-sja1000` using QNX 8.0's pulse-based `can_resmgr_attach_intr()`.
- Runs `can-bench-workload` in four phases: a dedicated `ABORT_RACE` probe first (urgent frame submitted while the first low-priority frame is still contending, targeting **Case A clean abort**), then the paired `FIFO` → `PRIO` → `PRIO_ABORT` phases sending 6 low-priority frames (`0x400`–`0x405`) plus 1 urgent frame (`0x050`) each (**Case B late abort** in `PRIO_ABORT`).
- Streams the live serial console output, prints a side-by-side comparison table, and writes an offline HTML report and virtual-clock bus trace.

Useful flags:
```powershell
# Print only the final comparison table (hide raw QNX boot logs)
python scripts/run_qemu_demo.py --quiet

# Reproducible run: pin the instruction clock (stable ordering on any host,
# and the ABORT_RACE probe reliably resolves as a clean abort: ok=1, late=0)
python scripts/run_qemu_demo.py --quiet --icount-shift 7

# Watch the guest screen: VNC server on localhost:5901
python scripts/run_qemu_demo.py --display vnc
#   then point any VNC viewer (TigerVNC, RealVNC, Remmina) at localhost:5901
#   The installed QEMU build has only 'none' and 'dbus' display backends, so
#   --display gtk / --display sdl fail fast with an explicit message. Rebuild
#   QEMU with --enable-gtk or --enable-sdl to use them.

# Keep the raw serial console as evidence
python scripts/run_qemu_demo.py --quiet --save-console

# Test 500 kbps bus timing
python scripts/run_qemu_demo.py --bitrate 500000 --bg-burst 4

# Test legacy QEMU zero-bit-time mode (bitrate=0)
python scripts/run_qemu_demo.py --bitrate 0 --bg-burst 0 --quiet

# Force rebuild of QNX binaries & IFS image before booting
python scripts/run_qemu_demo.py --rebuild
```

### 2b. The CAN bus analyser (instrument view, two feeds)
```powershell
# (a) the real QNX driver on the emulated SJA1000, live while the guest boots
python scripts/can_scope.py --source qemu --live

# (b) the deterministic C model scenario (abort Cases A/B/C) in ~2 s
python scripts/can_scope.py --source sim

# single self-contained capture, no local server (share/record this)
python scripts/can_scope.py --source sim --static --no-open

# or via the repo Makefile (WSL/Linux/macOS make; see `make help`)
make demo        # record a fresh QNX + QEMU run
make dashboard   # serve the workbench for that run
make report      # standalone offline report from the newest trace
```
The analyser is a logic-analyser style instrument, not a report: one shared
time axis with

- **CAN_H / CAN_L / differential waveforms** in volts at the real bit time
  (both feeds drive real wire time: the bus advances by the programmed nominal
  bit time, and the QEMU trace also carries the measured `bit_time_ns`),
- a **protocol decode band** (`SOF · ID · RTR/IDE · DLC · DATA · CRC · ACK ·
  EOF`) with ISO 11898 bit stuffing highlighted. CRC, ACK and EOF are decoded
  from facts measured by the model — the trace carries `crc15`, the ACK slot
  level and the exact stuffed `wire_bits`. Frames that never completed (clean
  abort, arbitration loss) stop at the last bit they actually drove and the
  pane says so instead of inventing a tail,
- **bus-owner, IRQ and TX-state lanes** plus `CMR.AT` / arbitration-loss markers,
- **SJA1000 register pane**: every real register write with offset and value —
  the QEMU feed now traces the guest's actual PeliCAN writes (`MOD`, `IER`,
  `BTR0/1`, the `TXB0` load and the `CMR` transmit request), and the sim feed
  logs the model's writes,
- **driver pane**: for the QEMU feed it shows the guest's own policy results —
  FIFO vs PRIO vs PRIO_ABORT, the transmitted order, urgent latency and
  abort req/ok/late (from `build/qnx/qemu-demo-phases.json`); for the sim feed
  it shows the derived model metrics (latency, jitter, abort ratio, inversions),
- a **frames dock** with payload bytes, outcome and one-click zoom to any frame.

Drag to pan, wheel to zoom, `Fit`/`Frame` to reframe, `A`/`B` for time cursors.
With `--live` the waveform grows as the guest transmits (the QEMU trace is
line-buffered), so you watch the driver work on the wire. The page fetches only
the bytes it has not seen yet (`/api/trace?offset=N&run=<id>`), so a run in
progress is appended, never re-read. Measured on the 2026-12-11 `e48dad` run:
the trace appeared at 2 998 B / 34 lines, reached 30 549 B / 330 lines, then
33 762 B / 364 lines, and the browser's own requests were `offset=0` (13 137 B)
→ `offset=13137` (17 412 B) → `offset=30549` (3 213 B). When a new run replaces
the file the server answers `409` with the new run id and the page restarts from
zero, so bytes from two runs are never spliced together.

> The QEMU feed's `can_scope.py --live` runs the same demo as §2, so you can
> also keep the terminal output next to the instrument.

### 2c. Watch the C Simulation Timeline (report view)
```powershell
python scripts/run_sim_view.py --open
```
This builds `tests/sim/sim_demo`, runs the same deterministic scenario
(priority inversion → arbitration losses → `CMR.AT` abort-race Case C → urgent
preemption), and renders `build/sim/sim-timeline.html`: a self-contained,
offline animation with a playhead, per-node frame bars, bit-level arbitration
strips, and derived latency / jitter / abort / inversion metrics. The same data
is written as NDJSON to `build/sim/sim-trace.ndjson`.

> The QNX demo uses `-icount shift=auto`, which follows host speed, so with a
> busy host the urgent frame can be delayed. Use `--icount-shift 7` when you
> need the same ordering (`FIFO` → urgent last, `PRIO`/`PRIO_ABORT` → urgent
> after `0x402`) on every run.

### 2d. Standalone offline report (same data layer as the workbench)
```powershell
# newest trace on disk
python scripts/build_report.py --source auto

# a specific feed, or an explicit file
python scripts/build_report.py --source qemu
python scripts/build_report.py --source sim --out build/report/model.html --open
```
The report is one HTML file with no server, no CDN and no network access: the
trace bytes, the guest phase report and the run manifest are embedded as a
single JSON payload, and the same `Core`/`Render`/`Scope` JavaScript that drives
the live workbench renders the document. Both front ends therefore call
`Core.assemble(trace, phases, manifest, state)` on the same bytes — a metric in
the report cannot disagree with the workbench. Verified on the recorded QEMU
run: both sides produced the identical SHA-256 digest over the derived metrics
(`85b9a1d0…`), the same 364 events / 27 frames / 27 decoded wire matches, and
the same guest latencies. The report also renders from `file://` in Edge with no
console errors; print CSS turns it into a paginated PDF via the Print button.

Run identity is recorded per execution in `build/qnx/run.json` (and
`build/sim/run.json` for the C model): `run_id`, lifecycle status, configuration,
artifact sizes and SHA-256, and the command that produced them. The phase
sidecar carries the same `run_id`. If the trace on disk no longer matches the
manifest digest the workbench says so (`Digest match FAIL`, `stale`), and if
either side lacks a run id the pairing check reports `NOT AVAILABLE` rather
than implying the numbers belong to the displayed trace.

### 3. View the HTML Report & Virtual-Clock Bus Trace
```powershell
start build\qnx\demo-report.html
```
- **HTML summary report:** `build/qnx/demo-report.html`
- **Virtual-clock CAN trace (NDJSON):** `build/qnx/qemu-demo-bus.ndjson`

### 4. (Optional) Interactive QNX 8.0 Shell Inside QEMU
To drop directly into QNX `ksh` inside QEMU:
```powershell
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && qemu-system-x86_64 -machine pc -cpu max -m 512M -smp 1 -nographic -no-reboot -object can-bus,id=canbus0,bitrate=20000,bg-burst=6 -device kvaser_pci,canbus=canbus0 -kernel build/qnx/qnx-can.ifs"
```
Inside QNX `#`, try:
- `pidin` — inspect running QNX processes (`pci-server`, `dev-can-sja1000`, `devc-ser8250`)
- `pci-tool -v` — inspect the `kvaser_pci` (`10e8:8406`) PCI configuration
- `can-bench-workload -a -d /dev/can0/tx0 -n 6` — re-run the 3-policy CAN benchmark

Exit QEMU with **`Ctrl+A`** followed by **`X`**.

### 5. (Optional) QNX Momentics Target (`qconn` on `127.0.0.1:8000`)
```powershell
python scripts/run_momentics_target.py --open-ide   # boot target + launch Momentics
python scripts/run_momentics_target.py --check      # boot, probe :8000, shut down
```
The guest image `guest/qnx-can-momentics.build` starts `io-sock` on VirtIO-Net,
brings up `vtnet0` and runs `qconn`; QEMU forwards host port 8000 into the guest,
so the IDE connects to `127.0.0.1:8000`. Verified reachable from both WSL and
Windows. Stop the target with **Ctrl+C**. Add `--rebuild` after guest changes.

---

## Full Environment Setup (From Scratch)

### A. WSL Ubuntu Build Tools & Patched QEMU 9.2.4
Inside WSL Ubuntu (`wsl -d Ubuntu`):
```bash
sudo apt-get update
sudo apt-get install -y build-essential gdb meson ninja-build pkg-config \
  libglib2.0-dev libpixman-1-dev libslirp-dev libcap-ng-dev libattr1-dev liburing-dev git
```
Clone QEMU `stable-9.2`, apply the project's timed CAN bus patch, and install:
```bash
cd /opt
sudo git clone --depth=1 --branch stable-9.2 https://gitlab.com/qemu-project/qemu.git qemu
cd /opt/qemu
sudo git apply "/mnt/c/Users/LOUJAN B/QNX/qemu-patches/0001-timed-can-bus-sja1000-abort.patch"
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

### B. QNX SDP 8.0 + CAN DDK (Free Non-Commercial License)
1. Register for a free non-commercial license at **[https://www.qnx.com/getqnx](https://www.qnx.com/getqnx)** and download **QNX Software Center**.
2. **Windows note (if your Windows username contains spaces, e.g. `LOUJAN B`):**
   QNX Software Center (Eclipse) rejects spaces in its default workspace path (`C:\Users\<User>\.qnx\swupdate`). Add the following lines right before `-vmargs` in `C:\QNX\QNX Software Center\qnxsoftwarecenter.ini`:
   ```text
   -data
   C:\QNX\workspace
   ```
3. Install **QNX Software Development Platform 8.0** into a space-free path such as `C:\QNX\qnx800`, and install package **`com.qnx.qnx800.target.connectivity.can`** (CAN DDK).

### C. Building the QNX Guest Binaries & Multiboot IFS
From Windows Command Prompt or PowerShell:
```powershell
cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest clean && make -C guest ifs"
```
Outputs in `build/qnx/`:
- `dev-can-sja1000` — QNX 8.0 CAN resource manager (`libcan`, `libpci`, `can_tx_core`)
- `can-bench-workload` — Paired CAN burst workload
- `qnx-can.ifs` — Bootable multiboot QNX 8.0 ELF image

---

## Running Verification & Test Suites

### Python L0/L1 Host Evidence Tests (`pytest`)
```powershell
python scripts/run_host_tests.py
```

### C99 Driver & SJA1000 Simulation Tests (WSL GCC)
```powershell
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && make -C tests/driver test && make -C tests/sim test"
```

### With AddressSanitizer & UndefinedBehaviorSanitizer
```powershell
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && make -C tests/driver clean && make -C tests/driver CFLAGS='-std=c99 -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -g' test"
wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && make -C tests/sim clean && make -C tests/sim CFLAGS='-std=c99 -Wall -Wextra -Werror -pedantic -fsanitize=address,undefined -g' test"
```

### Determinism Check (`-icount shift=<fixed>`)
`-icount shift=auto` follows host speed, so two cold boots produce the same
event order but not the same virtual timestamps. A fixed shift pins the
instruction clock and makes the run sequence reproducible:
```powershell
# cold boot x2: sequence + wire order are the pass criteria, bytes usually differ
python scripts/check_determinism.py --runs 2 --icount-shift 7

# record once, replay once: byte-identical canonical trace (the G3 artifact)
python scripts/check_determinism.py --mode replay --icount-shift 7
```
The checker keeps every raw trace under `build/qnx/determinism/` and reports
three independent criteria — exact bytes, event sequence, and DUT wire order —
plus the residual timestamp drift. `--mode cold` exits non-zero only if the
sequence or wire order diverges; `--mode replay` also requires exact bytes,
and in that mode the recorded log is replayed so the trace is reproducible
byte-for-byte (drift 0 ns).

---

## Collaboration & Contracts
Before modifying any module, read:
- [AGENTS.md](AGENTS.md) — strict directory ownership (`driver/` vs `sim/`), C99/zero-malloc rules, commit discipline
- [ARCHITECTURE.md](ARCHITECTURE.md) — CAN TX core & abort-race state machine design
- [TOOLS_AND_TECHNOLOGIES.md](TOOLS_AND_TECHNOLOGIES.md) — approved toolchain & QNX 8.0 pulse-based IRQ requirements
- [docs/INTERFACES.md](docs/INTERFACES.md) — shared HAL (`sja1000_hal_t`), PeliCAN register map, and `can_frame_t` contracts
