# Real-Time CAN Bus Priority-Inversion Mitigation & SJA1000 Abort-Race Validation Framework

## 1. Executive Summary & Problem Statement

In real-time automotive and industrial embedded systems, the Controller Area Network (CAN, ISO 11898-1) relies on non-destructive bitwise arbitration: dominant bits (`0`) overwrite recessive bits (`1`), ensuring the highest-priority message (lowest numerical identifier) always wins access to the bus.

However, a critical bottleneck exists at the **node level**:
1. **Single Hardware Transmit Buffer**: The widely used Philips/NXP SJA1000 stand-alone CAN controller (and similar legacy controllers) possesses only a **single transmit buffer** window (13 bytes in PeliCAN mode).
2. **Head-of-Line (HoL) Blocking & Priority Inversion**: Once a low-priority message is loaded into the controller's TX buffer and transmission is requested (`CMR.TR = 1`), it holds the hardware buffer. If an urgent, safety-critical message arrives in the host application stack, it cannot be submitted to the controller until the pending low-priority message finishes transmitting or is removed. If the bus is busy or contending, the low-priority frame may wait indefinitely or delay the urgent frame, causing **priority inversion**.
3. **Hardware Abort Race Condition**: The SJA1000 provides an Abort Transmission command (`CMR.AT = 1`). However, hardware abort is asynchronous and non-deterministic with respect to bus state:
   - If the controller has already won bus arbitration and started transmitting, ISO 11898-1 prevents arbitrary abortion. The frame will complete transmission (`SR.TCS = 1`, `SR.TBS = 1`).
   - If the controller loses arbitration or the frame has not yet accessed the bus, the abort succeeds (`SR.TCS = 0`, `SR.TBS = 1`).
   - An unhandled race between software writing `CMR.AT` and hardware firing the Transmit Interrupt (`IR.TI`) can lead to duplicated frames, dropped frames, or driver deadlock.

---

## 2. Project Vision & Research Objectives

The objective of this project is to design, implement, and formally validate a production-grade, portable CAN transmission management system that eliminates priority inversion through **PRIO+ABORT** scheduling, paired with a cycle-accurate **QEMU simulation and fault-injection platform**.

### Key Objectives
1. **Portable C TX Policy Core**: Develop an OS-agnostic, zero-heap, deterministic driver core capable of executing:
   - **FIFO Policy** (Baseline reference)
   - **Priority Queue Policy** (Software priority sorting without hardware abort)
   - **PRIO+ABORT Policy** (Dynamic preemption of lower-priority frames in the SJA1000 buffer upon arrival of higher-priority frames)
2. **Deterministic Abort-Race Resolution**: Implement a formally verified state machine that handles all timing interleavings of `CMR.AT`, `SR.TCS`, and `IR.TI` without frame loss or duplication.
3. **QEMU Simulation & Injection Platform**: Emulate the SJA1000 PeliCAN mode with accurate register timing, arbitration capture (`ALC`), error capture (`ECC`), and programmable bus contention to stress-test the driver.
4. **Comparative Empirical Evaluation**: Measure and report:
   - Worst-case latency of high-priority messages under bus saturation (>80% bus load).
   - Rate of successful aborts vs. "too-late" completed transmissions.
   - Buffer residency time and deadline miss ratios across FIFO vs. PRIO vs. PRIO+ABORT.

---

## 3. High-Level System Division

The project is structured into two cleanly decoupled modules owned by two AI-assisted engineering members:

```
+-----------------------------------------------------------------------+
|                             USER APPLICATION                          |
+-----------------------------------------------------------------------+
                                   |
                                   v
+-----------------------------------------------------------------------+
|           MEMBER 2: PORTABLE C TX POLICY CORE (SOFTWARE)             |
|                                                                       |
|  +--------------------+  +--------------------+  +-----------------+  |
|  | Fixed Frame Pool   |  | Priority Queue     |  | FIFO Queue      |  |
|  +--------------------+  +--------------------+  +-----------------+  |
|  +-----------------------------------------------------------------+  |
|  |              PRIO + ABORT Policy State Machine                  |  |
|  |           (Deterministic Hardware Abort-Race Handler)           |  |
|  +-----------------------------------------------------------------+  |
+-----------------------------------------------------------------------+
                                   |
               Shared Hardware Abstraction Layer (HAL)
                    (docs/INTERFACES.md Contract)
                                   |
                                   v
+-----------------------------------------------------------------------+
|             MEMBER 1: QEMU SIMULATION & TESTBENCH (HARDWARE)          |
|                                                                       |
|  +--------------------+  +--------------------+  +-----------------+  |
|  | SJA1000 Peripheral |  | CAN Arbitration    |  | Abort & Timing  |  |
|  | Model (PeliCAN)    |  | Emulation Bus      |  | Model           |  |
|  +--------------------+  +--------------------+  +-----------------+  |
|  +--------------------+  +--------------------+  +-----------------+  |
|  | Fault & Traffic    |  | Probes & Tracing   |  | QEMU Testbench  |  |
|  | Injector           |  | (PCAP / Event Log) |  | Harness         |  |
|  +--------------------+  +--------------------+  +-----------------+  |
+-----------------------------------------------------------------------+
```

---

## 4. Expected Outcomes

- A zero-dynamic-allocation C library (`can_tx_core`) ready for deployment on RTOS (QNX, FreeRTOS, Zephyr) or bare-metal targets.
- A fully reproducible QEMU test harness capable of generating controllable bus contention, logging message latencies, and verifying abort-race safety.
- Comprehensive trace reports validating that high-priority CAN frames experience bounded, minimal latency even during heavy background transmission loads.
