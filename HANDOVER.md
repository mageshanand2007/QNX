# Project Handover — Timed CAN Bus for QNX 8.0 (SJA1000 + Patched QEMU)

> **Snapshot Date:** 2026-12-05  
> **Active Branch:** `feature/qemu-simulation` (pushed to `origin` at `505ad5d`)  
> **Workspace Root:** `C:\Users\LOUJAN B\QNX` (WSL path: `/mnt/c/Users/LOUJAN B/QNX`)  
> **Uncommitted WIP on Disk:** [guest/qnx-can-momentics.build](file:///C:/Users/LOUJAN%20B/QNX/guest/qnx-can-momentics.build) (untracked) & `-g` / `momentics` target edits in [guest/Makefile](file:///C:/Users/LOUJAN%20B/QNX/guest/Makefile)

---

## 1. Project Intention & Core Focus

### Why This Project Exists
In real-time automotive and industrial CAN (ISO 11898-1) systems, bus arbitration guarantees that the lowest numerical CAN ID wins the wire. However, legacy single-buffer controllers such as the **Philips/NXP SJA1000** suffer from **node-level Head-of-Line (HoL) blocking and priority inversion**: once a low-priority frame occupies the single 13-byte PeliCAN TX buffer, an urgent safety-critical frame arriving later in software cannot reach the wire until the low-priority frame finishes or is aborted.

Issuing an asynchronous Hardware Abort (`CMR.AT = 1`) introduces a classic **hardware/software abort race**:
- **Case A (Clean Abort):** Frame had not won bus arbitration → canceled cleanly (`SR.TBS = 1`, `SR.TCS = 0`); driver preserves the aborted frame in software and immediately dispatches the urgent frame.
- **Case B (Late Abort):** Frame already won arbitration and completed on the wire (`SR.TBS = 1`, `SR.TCS = 1`) → driver retires it as transmitted without duplication or loss.
- **Case C (Arbitration Loss During Abort):** Hardware lost arbitration while `AT` was active (`SR.TBS = 1`, `SR.TCS = 0`, `IR.ALI = 1`, `ALC` captured) → auto-retransmission is suppressed; frame is preserved safely in software.

### Our Guiding Focus & Constraints
Per [Idea.md](file:///C:/Users/LOUJAN%20B/QNX/Idea.md), [ARCHITECTURE.md](file:///C:/Users/LOUJAN%20B/QNX/ARCHITECTURE.md), and [TOOLS_AND_TECHNOLOGIES.md](file:///C:/Users/LOUJAN%20B/QNX/TOOLS_AND_TECHNOLOGIES.md):
1. **Real QNX 8.0 + Real CAN DDK + Real QEMU:** Run actual QNX Neutrino 8.0 guest binaries linked against `libcan.a` talking over PCI I/O ports (`kvaser_pci`) and IOAPIC interrupts—never substitute a Python-only mock for guest validation.
2. **Zero-Cost, Software-Only Lab:** Free **QNX Everywhere** non-commercial license + open-source patched QEMU 9.2.4 + C99/Python host tooling. All bus workloads are synthetic and isolated inside the emulator.
3. **Deterministic Zero-Heap Core:** `driver/` contains pure ANSI C99 (`-std=c99 -Wall -Wextra -Werror -pedantic`) with zero `malloc()`/`free()` and zero OS headers.
4. **Independent Evidence Separation:** Keep the Python reference model ([refmodel/](file:///C:/Users/LOUJAN%20B/QNX/refmodel/simulator.py)) and RTA bound engine ([host/bounds.py](file:///C:/Users/LOUJAN%20B/QNX/host/bounds.py)) decoupled from the QEMU C model and QNX driver.

---

## 2. Architecture & Our Best Parts

```text
+-----------------------------------------------------------------------------+
|  QNX 8.0 Guest VM (QEMU x86_64)                                             |
|                                                                             |
|  [can-bench-workload] --devctl(TX_FRAME_RAW/SET_PRIO)--> [dev-can-sja1000]  |
|                                                             |               |
|    CAN DDK (libcan.a): can_resmgr_init + can_resmgr_attach_intr (pulse IRQ) |
|    Portable Core (driver/): frame_pool -> prio/fifo queue -> can_tx_core    |
|    PCI + HAL (pci/pci.h): in8/out8 -> BAR1 (SJA1000), BAR0 (S5920 INTCSR)   |
+--------------------------------------+--------------------------------------+
                                       | PCI I/O + IOAPIC IRQ 11 (B0:D4:F0)
                                       v
+-----------------------------------------------------------------------------+
|  Patched QEMU 9.2.4 (qemu-patches/0001-timed-can-bus-sja1000-abort.patch)   |
|                                                                             |
|  [kvaser_pci + can_sja1000] <--> [can-bus (QEMU_CLOCK_VIRTUAL scheduler)]   |
|    - Worst-case Davis 2007 bit-times, arb_start -> arb_win -> tx_done       |
|    - Real CMR.AT abort race (CLEAN / ARB_LOST / LATE) + bg-burst injector   |
|    - Canonical virtual-clock NDJSON trace output (--trace-file)             |
+-----------------------------------------------------------------------------+
                                       ^
                                       | Independent Cross-Check
+--------------------------------------+--------------------------------------+
|  Host Verification & Evidence Plane                                         |
|  - sim/ + tests/sim/        : Standalone C99 SJA1000 + 4-node bus + ASan    |
|  - tests/driver/            : Portable C unit tests (mock HAL) + ASan       |
|  - refmodel/ + host/        : Discrete-event oracle, T0/T1/T2 RTA, verdicts |
|  - scripts/run_qemu_demo.py : One-command paired runner + HTML reporter     |
+-----------------------------------------------------------------------------+
```

### Standout Engineering Highlights ("Best Parts")

1. **QNX 8.0 Pulse-Based CAN-DDK Integration (Solved Real `libcan.a` & IOAPIC Internals)**
   - Complies with [TOOLS_AND_TECHNOLOGIES.md §4.3](file:///C:/Users/LOUJAN%20B/QNX/TOOLS_AND_TECHNOLOGIES.md) (QNX 8.0 removed legacy `InterruptAttach()`): [qnx_sja1000_driver.c](file:///C:/Users/LOUJAN%20B/QNX/guest/qnx/qnx_sja1000_driver.c) uses `can_resmgr_init()`, `can_resmgr_attach_intr()`, and `InterruptUnmask()` inside `event_handler()`, protected by a `PTHREAD_PRIO_INHERIT` mutex.
   - **Critical `libcan.a` `io_devctl` contract discovery:** Disassembly of QNX 8.0 `libcan.a` (`resmgr.o`) showed that `drvr_funcs.devctl()` must return **`(int)sizeof(*dstats)`** (positive output byte count) for handled output devctls like `CAN_DEVCTL_GET_STATS`, `0` (`EOK`) for input-only `CAN_DEVCTL_SET_PRIO`, and **`errno = ENOTSUP; return -1;`** so unhandled devctls fall through to `libcan`'s built-in `CAN_DEVCTL_TX_FRAME_RAW` / `WRITE_CANMSG_EXT` queue dispatcher.
   - **QEMU PIIX3 IOAPIC IRQ routing fix:** `pci_hw-Intel_x86.so` defaulted `kvaser_pci` (`B0:D4:F0` Pin A) to IRQ 10, while QEMU's `info pic` showed `IOAPIC IRR 11`. Adding an explicit `[interrupts]` entry in `pci_hw.cfg` inside [qnx-can.build](file:///C:/Users/LOUJAN%20B/QNX/guest/qnx-can.build) aligned QNX with **IRQ 11**, enabling live `tx_frames: 7, tx_irqs: 7`.

2. **Minimal-Diff QEMU 9.2.4 `QEMU_CLOCK_VIRTUAL` Timed CAN Bus Patch**
   - Stored cleanly as [0001-timed-can-bus-sja1000-abort.patch](file:///C:/Users/LOUJAN%20B/QNX/qemu-patches/0001-timed-can-bus-sja1000-abort.patch) and applied/installed in WSL (`/usr/local/bin/qemu-system-x86_64`).
   - Adds QAPI-validated `CanBusProperties` (`bitrate`, `bg-burst`, `trace-file`) to `can-bus`.
   - **Zero regression:** When `bitrate=0` (default), stock QEMU zero-bit-time delivery is preserved unchanged.
   - When `bitrate > 0`, `can_sja1000` locks `SR.TBS = 0` on `CMR.TR`, schedules arbitration (`13` / `33` bit times) and the exact ISO-stuffed frame length (CRC-15 plus stuffing computed in the model; `SOF..EOF`), handles `CMR.AT` aborts cleanly vs. late, injects synthetic `0x300+i` background contention via `bg-burst`, and logs nanosecond NDJSON traces with `crc15`, the ACK slot level and `wire_bits`.

3. **Zero-Heap C99 Core + Clean-Abort Tie-Breaking Fix**
   - [can_tx_core.c](file:///C:/Users/LOUJAN%20B/QNX/driver/can_tx_core.c), [frame_pool.c](file:///C:/Users/LOUJAN%20B/QNX/driver/frame_pool.c), and [queue.c](file:///C:/Users/LOUJAN%20B/QNX/driver/queue.c) compile cleanly under **both** Host GCC 15 (`-std=c99 -Wall -Wextra -Werror -pedantic` + ASan/UBSan) and QNX `qcc -Vgcc_ntox86_64` with zero code duplication (`guest/Makefile` links `../driver/*.c` directly).
   - Fixed a subtle priority-queue tie-breaking bug in `can_tx_core.c`: frames loaded directly into an idle SJA1000 buffer now receive `core->prio_queue.next_seq++` instead of `0`, preserving FIFO arrival order if cleanly aborted and re-queued behind same-ID frames.

4. **End-to-End Empirical Proof of Priority-Inversion Mitigation on Real QNX 8.0**
   - Under `bitrate=20000`, `bg-burst=6` in QEMU (`python scripts/run_qemu_demo.py --quiet`), all 3 policies switch dynamically in one boot via `CAN_DEVCTL_SET_PRIO`:
     - **`FIFO`:** Urgent `0x050` delayed behind `0x400..0x405` → **`93,768 us`** (`0x400 -> 0x401 -> 0x402 -> 0x403 -> 0x404 -> 0x405 -> 0x050`).
     - **`PRIO`:** Urgent `0x050` jumps ahead of queued low-priority frames → **`15,014 us`** (`0x400 -> 0x401 -> 0x050 -> 0x402 -> 0x403 -> 0x404 -> 0x405`).
     - **`PRIO_ABORT`:** Issues hardware `CMR.AT` (`req=1, late=1`), urgent `0x050` completes in **`17,735 us`** (`0x400 -> 0x401 -> 0x050 -> 0x402 -> 0x403 -> 0x404 -> 0x405`).

5. **Independent Python L0/L1 Analytical & Reference Pipeline**
   - [refmodel/simulator.py](file:///C:/Users/LOUJAN%20B/QNX/refmodel/simulator.py) + [refmodel/timing.py](file:///C:/Users/LOUJAN%20B/QNX/refmodel/timing.py) independently model single-buffer SJA1000 arbitration & Cases A/B/C.
   - [host/bounds.py](file:///C:/Users/LOUJAN%20B/QNX/host/bounds.py) implements Davis 2007 exact busy-period Response-Time Analysis (`T0`) with precondition checks, alongside `T1`/`T2` tiers, trace replay oracle ([host/oracle.py](file:///C:/Users/LOUJAN%20B/QNX/host/oracle.py)), and verdict classification ([host/verdict.py](file:///C:/Users/LOUJAN%20B/QNX/host/verdict.py)).

---

## 3. Current Project Status & Verification Matrix

| Layer / Component | Files | Build & Test Status | Notes |
|---|---|---|---|
| **Driver Core (L3)** | `driver/*.{h,c}`, `tests/driver/` | ✅ **12/12 PASS** (GCC C99 `-Werror -pedantic` + ASan/UBSan clean) | Frame pool 3, FIFO/Priority queue 3, TX core + abort state machine 6 |
| **Standalone C Sim (L2/L3)** | `sim/*.{h,c}`, `tests/sim/` | ✅ **12/12 PASS** (GCC C99 `-Werror -pedantic` + ASan/UBSan clean) | 8 SJA1000/bus unit tests (incl. CRC-15 golden vectors + physical bit clock) + 4 E2E driver+sim integration tests |
| **Python Host Pipeline (L0/L1)** | `refmodel/`, `host/`, `tests/host/` | ✅ **27/27 PASS** (`pytest`, `16.11s`) | Davis 2007 RTA, refmodel Cases A/B/C, oracle, SHA-256 determinism, plus 15 presentation-layer tests (shared JS under Node, HTTP feed, offline report, API contract) |
| **Patched QEMU 9.2.4** | `qemu-patches/`, `/opt/qemu` | ✅ **Built & Installed** (`/usr/local/bin/qemu-system-x86_64`) | Both legacy (`bitrate=0`) and timed (`bitrate>0`) verified |
| **QNX 8.0 Guest Driver + IFS (L4)** | `guest/qnx/`, `guest/workload/`, `guest/qnx-can.build` | ✅ **Builds & Boots Cleanly** (`qcc` + `mkifs`, `7/7` TX per phase) | `CAN_DEVCTL_TX_FRAME_RAW`, `SET_PRIO`, `GET_STATS`, IRQ 11 verified |
| **Live Demo & HTML Report** | `scripts/run_qemu_demo.py` | ✅ **Verified** (`demo-report.html`, `qemu-demo-bus.ndjson`) | Tested at `20000` bps (`bg-burst=6`), `500000` bps (`bg-burst=4`), and `0` bps; trace includes per-register writes, wire facts and abort outcomes (latest run: 491 timestamped events, 35 frames, including the `ABORT_RACE` clean-abort probe); `--display vnc` serves the guest framebuffer on `localhost:5901` |
| **Trace Metrics & Visual Replay** | `sim/metrics.{h,c}`, `tests/sim/sim_demo.c`, `scripts/run_sim_view.py`, `scripts/can_scope.py` | ✅ **Verified** (instrument + `sim-timeline.html`, `sim-trace.ndjson`) | Latency/jitter/abort-ratio/priority-inversion metrics (ARCHITECTURE §3.2) + offline animated timeline + bit-accurate bus analyser fed by either the C model or the live QNX driver |
| **Local Workbench & Offline Report** | `scripts/can_scope.py`, `scripts/build_report.py`, `scripts/ui_*.py`, `scripts/run_manifest.py`, `Makefile`, `tests/host/test_presentation.py` | ✅ **Verified** (live incremental feed, `file://` report in Edge, identical metric digest) | Workbench serves `/api/state`, `/api/trace?offset&run` (incremental, `409` on run change) and `/api/phases`; the report embeds the same artifacts and runs the same `Core.assemble` code. Recorded QEMU run: report and workbench derived the identical SHA-256 metric digest (`85b9a1d0…`), 364 events / 27 frames / 27 decoded wire matches. Per-run manifest (`build/*/run.json`) carries `run_id`, lifecycle, config and artifact SHA-256; phase sidecar pairing reported as PASS, and as NOT AVAILABLE when either side has no run id |
| **Determinism Campaign (`L5`)** | `scripts/check_determinism.py` | ✅ **Replay mode byte-identical; cold boots sequence-stable** | `--mode replay`: bytes/sequence/order **PASS**, drift 0 ns (364 events). `--mode cold`: sequence + DUT wire order **PASS**, SHA-256 bytes **FAIL** (host-load drift) |
| **Momentics Target IFS (`qconn`)** | `guest/qnx-can-momentics.build`, `scripts/run_momentics_target.py` | ✅ **qconn reachable on `127.0.0.1:8000`** | The IFS boots io-sock on VirtIO-Net, brings up `vtnet0` and runs `qconn`; the launcher boots it, probes the port and cleans up. Verified from both WSL and Windows (`Test-NetConnection`). Configuring the target inside the Momentics GUI remains manual |

---

## 4. Known Issues, Limitations & Active WIP

1. **Momentics Remote Target (`guest/qnx-can-momentics.build`):**
   - Networking is now verified: `io-sock -d vtnet_pci` brings up `vtnet0`, and `qconn` accepts connections on `127.0.0.1:8000` from both WSL and Windows (`scripts/run_momentics_target.py --check` exits 0). QEMU must be started with `-netdev user,id=net0,hostfwd=tcp::8000-:8000 -device virtio-net-pci,netdev=net0`; the launcher does this.
   - Remaining: create/configure the target inside the Momentics IDE (GUI step) and exercise debug/source attach.
   - The committed driver source had a stray string fragment at `guest/qnx/qnx_sja1000_driver.c:255` that broke the QNX build; it is fixed and the Momentics IFS now rebuilds cleanly.
2. **Optional RX Device Under `CANDEV_MODE_RAW_FRAME`:**
   - `dev-can-sja1000` logs `can_resmgr_create_device(RX) failed (errno=2: No such file or directory)` when `verbosity >= 2`. TX (`/dev/can0/tx0`) works normally; if RX reception in QNX is later required, inspect why `libcan`'s `secpol_resmgr_attach` rejected `/dev/can0/rx0` (or switch to `CANDEV_MODE_IO`).
3. **QEMU Case A (`abort_ok`) & Case C (`arb_lost`) Timing Coverage:**
   - **Case A is now covered live**: the `ABORT_RACE` probe submits `0x050` right after the first low-priority frame, while background contention still holds the bus. With `--icount-shift 7` it reproducibly reports `abort_req=1, abort_ok=1, abort_late=0` and the trace records `abort_clean_queued` (verified twice). Without a pinned shift the outcome is timing-dependent.
   - The paired `PRIO_ABORT` phase exercises **Case B (`abort_late = 1`)** because `0x050` is submitted after the active frame crosses its arbitration window.
   - **Case C (`arb_lost`) remains open**: it is implemented in `qemu-patches/0001-timed-can-bus-sja1000-abort.patch` and verified in `sim/` + `driver/` + `refmodel/`, but a live QEMU run has not captured an abort that loses arbitration. A sweep of six urgent-submission points (`-u 1..6`, fixed icount shift) produced `abort_clean_queued` every time: the background station always holds the bus ahead of the DUT, and the driver serialises submissions so `CMR.AT` arrives ~4.6 ms after the frame starts, past the ~0.75 ms arbitration window. Live Case C needs a driver-side asynchronous abort (or a bus-model change), not a tuning change.
   - The `ABORT_RACE` probe runs first and consumes the one-shot background burst, so the paired phases afterwards run on a quieter bus. The paired comparison stays valid (it measures policy ordering), but its urgent latencies are not directly comparable with earlier background-contended runs.
4. **Pending Governance / Contract Items:**
   - Review [docs/INTERFACES.md](file:///C:/Users/LOUJAN%20B/QNX/docs/INTERFACES.md) `[OPEN]` items (pool depth 32 vs 64, abort watchdog timeout, QEMU bus backend) and the ECC direction bit fix (`1=TX, 0=RX`) by both team members before merging `feature/qemu-simulation` into `main`.
   - Note `git` commits on `feature/qemu-simulation` touched `driver/can_tx_core.c` and `tests/driver/test_tx_core.c` for the `hw_frame_seq` tie-breaking bugfix — ensure Member 2 peer-reviews that diff prior to PR merge to `main`.
5. **QEMU Campaign Determinism (`L5`):**
   - `scripts/check_determinism.py --runs 2 --icount-shift 7` reports three criteria for independent cold boots: **event sequence PASS, DUT wire order PASS, exact SHA-256 bytes FAIL** (host-load-dependent drift, measured 1.1–6.9 ms; last run 2.69 ms). Cold-boot byte equality is therefore not claimed.
   - `scripts/check_determinism.py --mode replay --icount-shift 7` records one boot and replays it: **all three criteria PASS, drift 0 ns, SHA-256 identical** (364 events). That replay is the canonical G3 artifact; cold-boot byte determinism remains open.
   - `run_qemu_demo.py --record/--replay` used to break when the log path contained a space (this repository lives under `C:\Users\LOUJAN B`), because the path was passed unquoted inside the QEMU command line. It is now shell-quoted, and the replay campaign above runs from the space-containing path.
6. **CAN Analyser Decode Limits (`scripts/can_scope.py`):**
   - Both feeds now carry register writes. The QEMU device model logs every guest write from `can_sja_mem_write()` (`reg_write` events, offset + value). The sim model logs its own writes.
   - The guest driver uses `0x06/0x07/0x08` for `BTR0/BTR1/OCR` (its own layout), while the portable PeliCAN map puts them at `0x05/0x06/0x07`; the register pane therefore names offsets per feed instead of forcing one map.
   - The full frame is decoded: `SOF · ID · RTR/IDE · DLC · DATA · CRC(15) · ACK · EOF`, with ISO 11898 stuffing. `crc15` is computed in C (`sim/wire.c`, and the same helpers in the QEMU model) with polynomial `0x4599`, init 0, no reflection, no final XOR, and the implementation is anchored by the CRC-15/CAN catalogue check value (`0x059E` for ASCII `"123456789"`) in a unit test. ACK is the measured slot level (dominant = a modelled receiver acknowledged). The exact stuffed `wire_bits` is likewise measured, so the decode can be cross-checked against the trace (`wire bits … matches the decoded stream`).
   - A frame that never reached the end of the wire (clean abort, arbitration loss) decodes only the bits it actually drove. The detail pane prints `planned … bits` vs `wire bits N` with `partial drive, no CRC/ACK/EOF on the wire`; no CRC/ACK is ever displayed for an incomplete frame.
   - Both feeds now advance by real wire time. The C model's `sim_bus_step()` only lets `dt_ns` elapse on an idle bus; SOF, arbitration and the on-wire remainder advance by the nominal bit time, and `wire_end_ns = arb_start_ns + wire_bits × bit_time`. The QEMU model sizes `tx_end_ns` from the exact stuffed length. Measured e2e: 8-byte standard frame = 113 bits = 226 µs at 500 kbps; a 2-byte frame = 83 bits; QEMU 8-byte frame = 120 bit cells at 20 kbps.


---

## 5. Machine Environment & Setup Notes

### Windows Host (`C:\QNX`)
- **QNX SDP 8.0:** `C:\QNX\qnx800` (`qnxsdp-env.bat`, `qcc` GCC 12.2.0, `mkifs.exe`, `dumpifs.exe`, `libcan.a`, `pci.h`, `qconn`, `pdebug`, `io-sock`).
- **QNX Software Center:** `C:\QNX\QNX Software Center\qnxsoftwarecenter.exe` — [qnxsoftwarecenter.ini](file:///C:/QNX/QNX%20Software%20Center/qnxsoftwarecenter.ini) patched with `-data C:\QNX\workspace` to avoid the space in `LOUJAN B`.
- **QNX Momentics IDE 8.0.3:** `C:\QNX\qnxmomenticside\qde.exe` — [qde.ini](file:///C:/QNX/qnxmomenticside/qde.ini) patched to `-Dosgi.instance.area.default=C:/QNX/ide-8.0.3-workspace` (space-free workspace created at `C:\QNX\ide-8.0.3-workspace`). Note: the post-install Desktop shortcut failed harmlessly because Windows Desktop is `C:\Users\LOUJAN B\OneDrive\Desktop`; Start Menu shortcut + `qde.exe` work directly.
- **Python:** Windows Python `3.11.9` with `pytest 8.4.2` (`pytest.ini` sets `testpaths = tests/host`).

### WSL2 Ubuntu (`Ubuntu` — 26.04.1 LTS)
- **Toolchain:** GCC 15.2.0 (`build-essential`, ASan/UBSan libs), `make 4.4.1`, `gdb 17.1`, `meson 1.10.1`, `ninja 1.13.2`.
- **QEMU 9.2.4:** Cloned at `/opt/qemu` (`stable-9.2`, patched with `0001-timed-can-bus-sja1000-abort.patch`), built in `/opt/qemu/build`, installed to `/usr/local/bin/qemu-system-x86_64`.

---

## 6. How to Run & Demonstrate Everything Today

From **Windows PowerShell** in `C:\Users\LOUJAN B\QNX`:

1. **Live QNX 8.0 + Timed QEMU Paired Simulation (FIFO vs PRIO vs PRIO_ABORT):**
   ```powershell
   python scripts/run_qemu_demo.py
   ```
   *(Add `--quiet` for summary table only, or `start build\qnx\demo-report.html` to view the offline HTML report and `build\qnx\qemu-demo-bus.ndjson` for virtual-clock bus events.)*

   **Watch the guest screen:** `python scripts/run_qemu_demo.py --display vnc`, then point any VNC viewer at `localhost:5901` (verified reachable from Windows). The installed QEMU has only the `none`/`dbus` display backends, so `--display gtk|sdl` fail fast with an explicit message.

   **Reproducible ordering:** add `--icount-shift 7`. With the default `shift=auto` the honest result is host-speed dependent — on a busy host the urgent frame can be delayed even in `PRIO_ABORT`.

2. **The CAN bus analyser — the instrument view (recommended for "see the hardware"):**
   ```powershell
   python scripts/can_scope.py --source qemu --live   # live QNX driver on emulated SJA1000
   python scripts/can_scope.py --source sim           # C model, abort Cases A/B/C, ~2 s
   ```
   One shared time axis: CAN_H / CAN_L / differential waveform at the real
   bit time, protocol decode (SOF..DATA, measured CRC-15 / ACK / EOF, ISO
   stuffing), bus-owner / IRQ / TX-state lanes, the SJA1000
   register pane (sim feed logs every register write, TXB included), the
   driver policy pane (real guest FIFO / PRIO / PRIO_ABORT results when fed by
   `--source qemu`), and a frames dock with payload bytes and click-to-zoom.
   `--static` writes the standalone report to `build/report/can-report-<feed>.html`
   (the same document `scripts/build_report.py` produces; open it with `file://`,
   no server needed). `make demo|dashboard|report|sim|test` wraps these commands
   where `make` is available (WSL/Linux/macOS); on Windows without make run the
   printed Python command directly.

3. **Watch the Standalone C Simulation Timeline (report view, no QNX boot):**
   ```powershell
   python scripts/run_sim_view.py --open
   ```
   Builds `tests/sim/sim_demo`, replays a priority-inversion → arbitration-loss → `CMR.AT` Case C → urgent-preemption scenario, and opens `build\sim\sim-timeline.html` — an offline animation with a playhead, per-node frame bars, bit-level arbitration strips and the four ARCHITECTURE §3.2 metrics.

4. **All Automated Host & C Test Suites:**
   ```powershell
   python scripts/run_host_tests.py
   wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && make -C tests/driver test && make -C tests/sim test"
   ```

   **Formal verdict for a QNX+QEMU capture** (replays the bus trace through
   `host/oracle.py` + `host/verdict.py`):
   ```powershell
   python scripts/qemu_oracle.py
   ```
   Latest recorded run: replay **VALID** (28 DUT submissions), max DUT response
   68.5 ms, urgent response 5.6 ms, 1 clean abort, verdict **PASS**.

5. **Determinism Check (two independent cold boots):**
   ```powershell
   python scripts/check_determinism.py --runs 2 --icount-shift 7
   ```

6. **Clean QNX Guest + IFS Rebuild:**
   ```powershell
   cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest clean && make -C guest ifs"
   ```

---

## 7. Prioritized Next Steps

### P0 — Connect Momentics to the Running Target (`scripts/run_momentics_target.py`)
1. Start the target: `python scripts/run_momentics_target.py --open-ide` (rebuilds nothing; add `--rebuild` after guest changes).
2. In Momentics, create a QNX target at `127.0.0.1:8000` (**QNX System Information** perspective) and verify `pidin`/`slog2info` over the connection.
3. Attach to `dev-can-sja1000` for source-level debugging (the IFS already ships `pdebug`).

### P1 — Case C (`arb_lost`) in Live QNX+QEMU
1. Case A is covered by the `ABORT_RACE` probe (`abort_ok=1`, `abort_clean_queued`, stable with `--icount-shift 7`). Remaining: make the abort request asynchronous (a second thread or non-blocking TX path in the driver) so `CMR.AT` can land inside the arbitration window; the six-point sweep showed the current serialised path is always past it.

### P2 — Determinism Campaign (`L5`) & Integration to `main`
1. Close the remaining byte-level determinism gap: `scripts/check_determinism.py` already proves the event sequence and DUT wire order are stable under `-icount shift=7`, but trace bytes still differ by ~7 ms of timestamp drift. Pin or canonicalise timestamps (or find the residual non-deterministic path in the QEMU CAN model) before claiming G3.
2. Conduct cross-member peer review (`driver/` vs `sim/` vs `docs/INTERFACES.md`), resolve `[OPEN]` items, and merge `feature/qemu-simulation` into `main` via PR.
