# System Architecture: CAN SJA1000 Driver & QEMU Emulation Platform

## 1. Architectural Overview & Boundaries

The system is architected as two decoupled, independently testable domains:
1. **Simulation Domain (Hardware Model & Testbench)** — Owned by **Member 1**
2. **Driver Domain (Portable TX Policy Core)** — Owned by **Member 2**

Communication between software and hardware occurs exclusively across a formal **Hardware Abstraction Layer (HAL)** specified in [docs/INTERFACES.md](file:///c:/Users/MAGESH%20ANAND%20U/OneDrive/Desktop/qnx/docs/INTERFACES.md).

```mermaid
graph TD
    subgraph "Driver Domain (Member 2)"
        APP["Application Layer"]
        CORE["can_tx_core API"]
        POOL["Fixed Frame Pool<br/>(Static Allocation)"]
        QUEUE["TX Queue Engine<br/>(FIFO / Priority Queue)"]
        POLICY["Policy & Abort-Race State Machine<br/>(PRIO+ABORT)"]
        HAL_SW["Driver HAL Interface<br/>(sja1000_read / sja1000_write)"]
    end

    subgraph "Simulation Domain (Member 1)"
        HAL_HW["QEMU MMIO / Port I/O Interface"]
        SJA["SJA1000 Controller Model<br/>(PeliCAN Registers & State)"]
        ARB["CAN Bus Arbitration Logic<br/>(ISO 11898-1 Bit-Level Model)"]
        INJ["Fault & Traffic Injector"]
        PROBE["Probes, Traces & Latency Metrics"]
    end

    APP --> CORE
    CORE --> POOL
    CORE --> QUEUE
    CORE --> POLICY
    POLICY --> HAL_SW
    HAL_SW <== "Register Access Contract" ==> HAL_HW
    HAL_HW --> SJA
    SJA <--> ARB
    INJ -.->|"Inject Competing Frames / Errors"| ARB
    ARB -.->|"Event & Timestamp Traces"| PROBE
    SJA -.->|"Interrupt Signal (IRQ / TI)"| POLICY
```

---

## 2. Driver Architecture (Member 2)

### 2.1 Design Constraints
- **Zero Dynamic Allocation**: No `malloc` or `free`. Static memory pool sized at compile time or initialization time.
- **Portability**: Pure ANSI C99. No platform-specific headers (`windows.h`, `pthread.h`, `unistd.h`) inside the core library.
- **Deterministic Complexity**: Queue insertion and extraction must have bounded time complexity ($O(1)$ for FIFO, bounded $O(N)$ or $O(\log N)$ for Priority Queue where $N \le 64$).
- **Reentrancy & Locking**: The core relies on caller-provided locking or critical section primitives (`lock()`, `unlock()`) to ensure thread-safety between application task context and interrupt context.

### 2.2 Transmit Policies
1. **FIFO Policy (`CAN_TX_POLICY_FIFO`)**:
   - Frames are transmitted strictly in the order they were submitted.
   - Baseline reference for performance and latency comparison.
2. **Priority Queue Policy (`CAN_TX_POLICY_PRIO`)**:
   - Frames are ordered in software by CAN Identifier priority (lowest numerical value = highest priority).
   - Once a frame is placed into the single hardware buffer, it is **not** aborted; subsequent higher-priority frames wait in software queue until the buffer frees.
3. **Priority with Preemptive Abort Policy (`CAN_TX_POLICY_PRIO_ABORT`)**:
   - Frames are ordered in software by CAN Identifier priority.
   - If a new frame arrives with higher priority than the frame currently in the hardware TX buffer, the driver immediately issues `CMR.AT` (Abort Transmission).
   - When the abort resolves, the driver preemptively loads the higher-priority frame into the hardware buffer.

### 2.3 The Abort-Race State Machine
The core must handle the three possible outcomes of an abort command:
1. **Clean Abort**: The hardware canceled the pending frame before it won bus arbitration (`SR.TBS == 1`, `SR.TCS == 0`).
   - Action: The aborted frame is retained at its proper priority position in the software queue. The new higher-priority frame is loaded and transmitted.
2. **Late Abort / Completed Transmission**: The pending frame completed transmission on the bus before the abort could take effect (`SR.TBS == 1`, `SR.TCS == 1`).
   - Action: The original frame is retired with `TX_SUCCESS` callback. The new higher-priority frame is now loaded and transmitted.
3. **Arbitration Loss During Abort**: SJA1000 lost arbitration, and because `AT` was set, auto-retransmission was suppressed (`SR.TBS == 1`, `SR.TCS == 0`, `ALC` captured).
   - Action: Identical to clean abort; the frame was safely unsent.

```
+--------------------+
|     STATE_IDLE     |<----------------------------------------+
+--------------------+                                         |
          | (Enqueue frame, load to SJA1000, write CMR.TR)     |
          v                                                    |
+--------------------+                                         |
| STATE_TRANSMITTING |----[ IR.TI received & SR.TCS == 1 ]-----+
+--------------------+       (Frame sent successfully)         |
          |                                                    |
          | (Higher priority frame queued; write CMR.AT)       |
          v                                                    |
+--------------------+                                         |
| STATE_ABORT_PENDING|                                         |
+--------------------+                                         |
     |          |                                              |
     |          +---[ IR.TI & SR.TCS == 1 ]--------------------+
     |                 (Abort too late, frame transmitted)     |
     |                                                         |
     +--------------[ IR.TI & SR.TCS == 0 & SR.TBS == 1 ]------+
                       (Abort succeeded, frame preserved)
```

---

## 3. Simulation & Emulation Architecture (Member 1)

### 3.1 SJA1000 Hardware Model
- **Emulation Target**: Philips/NXP SJA1000 in **PeliCAN Mode**.
- **Register Map**:
  - `MOD` (Mode Register, Address `0x00`)
  - `CMR` (Command Register, Address `0x01`): `TR`, `AT`, `RRB`, `CDO`, `SRR`
  - `SR`  (Status Register, Address `0x02`): `RBS`, `DOS`, `TBS`, `TCS`, `RS`, `TS`, `ES`, `BS`
  - `IR`  (Interrupt Register, Address `0x03`): `RI`, `TI`, `EI`, `DOI`, `WUI`, `EPI`, `ALI`, `BEI`
  - `IER` (Interrupt Enable, Address `0x04`)
  - `BTR0`/`BTR1` (Bus Timing Registers, Address `0x06`, `0x07`)
  - `ALC` (Arbitration Lost Capture, Address `0x0B`)
  - `ECC` (Error Code Capture, Address `0x0C`)
  - `TXB` (Transmit Buffer Window, Address `0x10` - `0x1C` in PeliCAN mode)
- **Arbitration Engine**:
  - Simulates multi-node CAN bus arbitration according to ISO 11898-1.
  - Dominant bit (`0`) overrides recessive bit (`1`).
  - Correct bit-by-bit comparison between SJA1000 TX frame and background injector frames.

### 3.2 Injection & Validation Harness
- **Fault & Traffic Injector**:
  - Ability to inject competing traffic with programmable CAN IDs and burst frequencies.
  - Ability to inject deliberate bus errors (stuff error, bit error, CRC error) to trigger SJA1000 error states (`ECC`).
- **Probing & Tracing**:
  - Accurate timestamping for every event: Frame Queue, HW Buffer Load, Bus Start, Arbitration Win/Loss, Abort Request, Frame ACK, IRQ Trigger.
  - Metrics calculation: End-to-end latency, jitter, abort success ratio, priority inversion count.

---

## 4. Architectural Boundaries & Cross-Domain Contract

| Domain | Responsible Member | Prohibited Actions |
|---|---|---|
| `sim/` | Member 1 | Must not alter driver queue logic or TX policy state machines. |
| `driver/` | Member 2 | Must not hardcode QEMU-specific internals or bypass the HAL. |
| `docs/INTERFACES.md` | Shared (Consensus Required) | Neither member may edit without explicit mutual agreement. |
| `tests/sim/` | Member 1 | QEMU integration tests. |
| `tests/driver/` | Member 2 | Driver unit and policy tests with mock HAL. |

---

## 5. Open Architectural Decisions `[OPEN]`

1. `[OPEN - Hardware Interface Type]`: Will SJA1000 be simulated as a PCI device (e.g. `kvaser_pci` / `pcm3680_pci`) or memory-mapped I/O (MMIO / ISA / platform bus)?
   - *Status*: OPEN. The driver HAL abstracts this via `read_reg`/`write_reg` pointers.
2. `[OPEN - Target Architecture]`: Is the QEMU target platform `x86_64`, `arm` (Cortex-M3/M4 or Cortex-A), or `riscv`?
   - *Status*: OPEN. Core driver C code remains strictly architecture-independent.
3. `[OPEN - Clock Frequency & Bit Rate]`: Default clock frequency (e.g. 16 MHz or 24 MHz) and default bus speed (500 kbps vs 1 Mbps).
   - *Status*: OPEN. To be configured via `sja1000_init_timing()` in `docs/INTERFACES.md`.
4. `[OPEN - Abort Watchdog Timeout]`: If hardware fails to set `TBS=1` within a defined interval after `CMR.AT`, what is the driver recovery procedure (soft reset vs. timeout error)?
   - *Status*: OPEN.
