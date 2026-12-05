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
   - When `bitrate > 0`, `can_sja1000` locks `SR.TBS = 0` on `CMR.TR`, schedules arbitration (`13` / `33` bit times) and full Davis-2007 worst-case frame duration on `QEMU_CLOCK_VIRTUAL`, handles `CMR.AT` aborts cleanly vs. late, injects synthetic `0x300+i` background contention via `bg-burst`, and logs nanosecond NDJSON traces.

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
| **Driver Core (L3)** | `driver/*.{h,c}`, `tests/driver/` | ✅ **12/12 PASS** (GCC 15 C99 + ASan/UBSan) | Frame pool, FIFO, Priority queue, Abort state machine |
| **Standalone C Sim (L2/L3)** | `sim/*.{h,c}`, `tests/sim/` | ✅ **8/8 PASS** (GCC 15 C99 + ASan/UBSan) | 5 SJA1000/bus unit tests + 3 E2E driver+sim integration tests |
| **Python Host Pipeline (L0/L1)** | `refmodel/`, `host/`, `tests/host/` | ✅ **12/12 PASS** (`pytest`, `0.41s`) | Davis 2007 RTA, refmodel Cases A/B/C, oracle, SHA-256 determinism |
| **Patched QEMU 9.2.4** | `qemu-patches/`, `/opt/qemu` | ✅ **Built & Installed** (`/usr/local/bin/qemu-system-x86_64`) | Both legacy (`bitrate=0`) and timed (`bitrate>0`) verified |
| **QNX 8.0 Guest Driver + IFS (L4)** | `guest/qnx/`, `guest/workload/`, `guest/qnx-can.build` | ✅ **Builds & Boots Cleanly** (`qcc` + `mkifs`, `7/7` TX per phase) | `CAN_DEVCTL_TX_FRAME_RAW`, `SET_PRIO`, `GET_STATS`, IRQ 11 verified |
| **Live Demo & HTML Report** | `scripts/run_qemu_demo.py` | ✅ **Verified** (`demo-report.html`, `qemu-demo-bus.ndjson`) | Tested at `20000` bps (`bg-burst=6`), `500000` bps (`bg-burst=4`), and `0` bps |
| **Momentics Target IFS (`qconn`)** | `guest/qnx-can-momentics.build` *(uncommitted WIP)* | ⚠️ **IN PROGRESS** | QNX + CAN pass (`7/7`), but `io-sock` failed (`if_up: network stack down: Bad file descriptor`), so `:8000` did not accept `qconn` yet |

---

## 4. Known Issues, Limitations & Active WIP

1. **Momentics Remote Target Networking (`guest/qnx-can-momentics.build` — Uncommitted WIP):**
   - `io-sock -m phy -m pci -d em` did not bring up `/dev/socket` or `em0` (`if_up: network stack down: Bad file descriptor`), causing `qconn` port `8000` connection test to time out.
   - Line 33 of `guest/qnx-can-momentics.build` was just edited to add `slog2info` and `pidin -p io-sock` diagnostics, **not yet rebuilt/booted**.
   - Note: `devs-vtnet_pci.so` (QNX's official QEMU NIC in `mkqnximage`) + `-device virtio-net-pci,netdev=net0` is also available in `C:\QNX\qnx800` as a cleaner alternative to `devs-em.so`.
2. **Optional RX Device Under `CANDEV_MODE_RAW_FRAME`:**
   - `dev-can-sja1000` logs `can_resmgr_create_device(RX) failed (errno=2: No such file or directory)` when `verbosity >= 2`. TX (`/dev/can0/tx0`) works normally; if RX reception in QNX is later required, inspect why `libcan`'s `secpol_resmgr_attach` rejected `/dev/can0/rx0` (or switch to `CANDEV_MODE_IO`).
3. **QEMU Case A (`abort_ok`) & Case C (`arb_lost`) Timing Coverage:**
   - Currently the paired QEMU run exercises **Case B (`abort_late = 1`)** because `can-bench-workload` submits `0x050` after the active frame crosses its arbitration window.
   - Case A (`abort_ok`) and Case C (`arb_lost`) are implemented in `qemu-patches/0001-timed-can-bus-sja1000-abort.patch` and verified in `sim/` + `driver/` + `refmodel/`, but still need a dedicated QEMU contention timing test (e.g., longer `bg-burst` or `10 kbps` + `-icount` so `0x050` lands while a lower-priority frame is queued behind `bg` or inside `arb_end_ns`).
4. **Pending Governance / Contract Items:**
   - Review [docs/INTERFACES.md](file:///C:/Users/LOUJAN%20B/QNX/docs/INTERFACES.md) `[OPEN]` items (pool depth 32 vs 64, abort watchdog timeout, QEMU bus backend) and the ECC direction bit fix (`1=TX, 0=RX`) by both team members before merging `feature/qemu-simulation` into `main`.
   - Note `git` commits on `feature/qemu-simulation` touched `driver/can_tx_core.c` and `tests/driver/test_tx_core.c` for the `hw_frame_seq` tie-breaking bugfix — ensure Member 2 peer-reviews that diff prior to PR merge to `main`.
5. **QEMU Campaign Determinism (`L5`):**
   - Authoritative `-icount shift=...` cold-boot repeatability checks and SHA-256 trace hash comparisons across two independent QNX+QEMU runs (per [TOOLS_AND_TECHNOLOGIES.md §5.3](file:///C:/Users/LOUJAN%20B/QNX/TOOLS_AND_TECHNOLOGIES.md)) have not yet been automated into a `host/` campaign script.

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

2. **All Automated Host & C Test Suites:**
   ```powershell
   python scripts/run_host_tests.py
   wsl -d Ubuntu -- bash -lc "cd '/mnt/c/Users/LOUJAN B/QNX' && make -C tests/driver test && make -C tests/sim test"
   ```

3. **Clean QNX Guest + IFS Rebuild:**
   ```powershell
   cmd /c "call C:\QNX\qnx800\qnxsdp-env.bat >nul && make -C guest clean && make -C guest ifs"
   ```

---

## 7. Prioritized Next Steps

### P0 — Finish Momentics IDE Live Target Connection (`guest/qnx-can-momentics.build`)
1. Rebuild and run `guest/qnx-can-momentics.build` to read the newly added `slog2info` and `pidin -p io-sock` diagnostics (`make -C guest momentics`).
2. Switch `io-sock` to VirtIO-Net (`-d vtnet_pci` + `devs-vtnet_pci.so`, QEMU `-device virtio-net-pci,netdev=net0` + `ifconfig vtnet0 10.0.2.15/24 up`) if `devs-em.so` requires missing PHY/ACPI config.
3. Verify `127.0.0.1:8000` returns the `qconn` banner from Windows, create `scripts/run_momentics_target.py`, and launch `C:\QNX\qnxmomenticside\qde.exe` connected to `127.0.0.1:8000` (**QNX System Information** perspective + `dev-can-sja1000` source debugging).

### P1 — Trigger & Verify Case A Clean Abort (`abort_ok > 0`) in Live QNX+QEMU
1. Add a QEMU campaign mode where `bg-burst` / `10 kbps` + `-icount` holds the bus occupied long enough for `0x050` to arrive while `0x400` is locked in `TXB` before winning arbitration, confirming `abort_ok >= 1` in live QNX output.
2. Feed `build/qnx/qemu-demo-bus.ndjson` directly into [host/oracle.py](file:///C:/Users/LOUJAN%20B/QNX/host/oracle.py) and [host/verdict.py](file:///C:/Users/LOUJAN%20B/QNX/host/verdict.py) so QNX+QEMU runs produce formal `PASS`/`VIOLATION` verdicts alongside `refmodel/`.

### P2 — Determinism Campaign (`L5`) & Integration to `main`
1. Run two cold boots under QEMU TCG single-vCPU `-icount` and compare SHA-256 hashes of canonical traces.
2. Conduct cross-member peer review (`driver/` vs `sim/` vs `docs/INTERFACES.md`), resolve `[OPEN]` items, and merge `feature/qemu-simulation` into `main` via PR.
