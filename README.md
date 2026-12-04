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
│   └── run_host_tests.py    # Unified Python (+ optional C) test runner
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
- Runs `can-bench-workload -a` across three back-to-back phases (`FIFO` → `PRIO` → `PRIO_ABORT`) sending 6 low-priority frames (`0x400`–`0x405`) plus 1 urgent frame (`0x050`).
- Streams the live serial console output, prints a side-by-side comparison table, and writes an offline HTML report and virtual-clock bus trace.

Useful flags:
```powershell
# Print only the final comparison table (hide raw QNX boot logs)
python scripts/run_qemu_demo.py --quiet

# Test 500 kbps bus timing
python scripts/run_qemu_demo.py --bitrate 500000 --bg-burst 4

# Test legacy QEMU zero-bit-time mode (bitrate=0)
python scripts/run_qemu_demo.py --bitrate 0 --bg-burst 0 --quiet

# Force rebuild of QNX binaries & IFS image before booting
python scripts/run_qemu_demo.py --rebuild
```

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

---

## Collaboration & Contracts
Before modifying any module, read:
- [AGENTS.md](AGENTS.md) — strict directory ownership (`driver/` vs `sim/`), C99/zero-malloc rules, commit discipline
- [ARCHITECTURE.md](ARCHITECTURE.md) — CAN TX core & abort-race state machine design
- [TOOLS_AND_TECHNOLOGIES.md](TOOLS_AND_TECHNOLOGIES.md) — approved toolchain & QNX 8.0 pulse-based IRQ requirements
- [docs/INTERFACES.md](docs/INTERFACES.md) — shared HAL (`sja1000_hal_t`), PeliCAN register map, and `can_frame_t` contracts
