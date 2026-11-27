# AGENTS.md — Multi-Agent Engineering Collaboration Protocol

> **CRITICAL**: This document is the binding operational agreement for all AI agents and engineers working in this repository. Every agent **must** read this file and `ARCHITECTURE.md` before performing any analysis, design, or code generation.

## 1. **Mandatory Pre-Flight Reading**:
   Every agent must read `AGENTS.md`, `ARCHITECTURE.md`, and `TOOLS_AND_TECHNOLOGIES.md` in full before reading or modifying code.

---

## 1. Core Operating Principles & AI Rules

All AI agents operating in this workspace must adhere strictly to these seven non-negotiable rules:

1. **Mandatory Pre-Flight Reading**:
   Every agent must read `AGENTS.md` and `ARCHITECTURE.md` in full before reading or modifying code.
2. **Strict Module Ownership**:
   Each agent works **only** on its assigned modules and directories. Never touch another member's files without explicit user approval.
3. **No Unilateral Interface Changes**:
   Shared interface contracts in `docs/INTERFACES.md` require formal agreement from both Member 1 and Member 2 before any code modification. Undecided details must remain marked as `[OPEN]`. Never invent APIs or hardware behaviour.
4. **Implementation and Peer Review Separation**:
   One agent implements a feature; the peer agent reviews the implementation against specifications, MISRA/embedded standards, and edge cases before integration.
5. **No Unauthorized Commits or Pushes**:
   Never run `git commit` or `git push` unless the user explicitly commands it in the prompt.
6. **Empirical Test Verification**:
   Always run test suites using actual execution tools and report real, unembellished console outputs, exit codes, and timing measurements. Never fabricate or assume test results.
7. **Architectural Preservation**:
   Preserve existing folder layout and architectural boundaries. Do not create duplicate files, wrapper shims, or unnecessary directory restructurings.
8. **Strict Technology Stack Compliance**:
   Every agent must read `TOOLS_AND_TECHNOLOGIES.md` in full before performing any analysis, design, implementation, or environment setup. Treat this document as the authoritative source of truth for all approved tools, technologies, frameworks, libraries, dependencies, and development environments. Never invent, introduce, substitute, or install unapproved technologies without explicit user approval. Respect all mandatory, optional, and excluded technology classifications. If the approved stack cannot satisfy a requirement, report the limitation, justify the proposed alternative, and obtain approval before proceeding. Strictly preserve the zero-cost and software-only constraints.
---

## 2. Team Division & File Ownership Matrix

| Area | Member 1 (Hardware / Emulation) | Member 2 (Software / Driver Core) | Shared / Consensus |
|---|---|---|---|
| **Primary Focus** | QEMU simulation, SJA1000 controller model, CAN bus arbitration, bit timing, hardware abort logic, fault injector, probes, traces, QEMU test harness | Portable C TX policy core, static frame pool allocator, priority queue, FIFO queue, PRIO+ABORT policy engine, abort-race resolution state machine, driver unit tests | Architecture, shared data structures, HAL interface, Git workflow |
| **Owned Directories** | `sim/`<br/>`tests/sim/` | `driver/`<br/>`tests/driver/` | `docs/`<br/>Root project metadata |
| **Owned Files** | QEMU launch scripts, SJA1000 emulation logic, virtual bus arbiter, traffic injector scripts, probe/trace analyzers | `driver/can_tx_core.c`, `driver/can_tx_core.h`, `driver/frame_pool.c`, `driver/queue.c`, driver unit test suites | `AGENTS.md`<br/>`ARCHITECTURE.md`<br/>`Idea.md`<br/>`docs/INTERFACES.md`<br/>`.gitignore` |
| **Prohibited Actions** | Modifying queue data structures, editing `driver/*` or `tests/driver/*` | Modifying SJA1000 hardware simulation models, editing `sim/*` or `tests/sim/*` | Unilaterally altering `docs/INTERFACES.md` |

---

## 3. Git Workflow & Branching Strategy

To prevent merge conflicts and preserve codebase integrity, all work proceeds on dedicated feature branches:

```
  main (protected stable baseline)
    |
    +---> feature/qemu-simulation (Member 1 active development)
    |
    +---> feature/can-driver      (Member 2 active development)
```

### 3.1 Branch Definitions
- **`main`**: The canonical integration branch. Contains only reviewed, passing code and stable documentation.
- **`feature/qemu-simulation`**: Dedicated branch for Member 1. All QEMU models, arbitration logic, injectors, probes, and QEMU-level integration tests live here.
- **`feature/can-driver`**: Dedicated branch for Member 2. All portable C driver code, queues, policy engines, and mock-HAL unit tests live here.

### 3.2 Branch Operations Guide
```bash
# Member 1 begins work on simulation:
git checkout -b feature/qemu-simulation main

# Member 2 begins work on driver:
git checkout -b feature/can-driver main

# Inspecting branch differences:
git diff main..feature/can-driver
git diff main..feature/qemu-simulation

# Synchronization rule:
# Never rebase or force-push shared branches without explicit user instruction.
```

---

## 4. Shared Coding Rules & Standards

### 4.1 Driver Core Rules (Member 2)
- **Standard**: ANSI C99 (`-std=c99 -Wall -Wextra -Werror -pedantic`).
- **Memory Allocation**: **Zero dynamic memory allocation**. `malloc()`, `calloc()`, `realloc()`, and `free()` are strictly forbidden. All frame pools, queue nodes, and buffers must be statically allocated.
- **Header Isolation**: Core driver files (`driver/*.c`, `driver/*.h`) must **never** include OS-specific headers (`windows.h`, `pthread.h`, `unistd.h`, `sys/*.h`). Only standard freestanding headers are permitted: `<stdint.h>`, `<stdbool.h>`, `<stddef.h>`.
- **Hardware Access**: Software must never perform direct raw pointer dereferencing to memory addresses. All hardware access must use the HAL function pointers defined in `docs/INTERFACES.md` (`sja1000_read_reg`, `sja1000_write_reg`).
- **Deterministic Latency**: Queue operations must have bounded time complexity. No unbounded loops.
- **Type Safety**: Use explicit fixed-width integer types (`uint8_t`, `uint16_t`, `uint32_t`, `int32_t`).

### 4.2 Simulation & Testbench Rules (Member 1)
- **Datasheet Accuracy**: The SJA1000 simulation must strictly match the Philips/NXP SJA1000 datasheet specification in PeliCAN mode.
- **Hardware Timing Fidelity**: Hardware abort (`CMR.AT`) and arbitration lost capture (`ALC`) must accurately emulate bus timing states (idle bus, ongoing dominant bit, lost arbitration, transmission completion).
- **Non-Destructive Logging**: Probes and tracing facilities must output non-blocking, timestamped log streams (microsecond resolution) suitable for latency and jitter analysis.

---

## 5. Testing & Verification Requirements

### 5.1 Member 1 (Simulation Test Suite)
- **Arbitration Verification**: Validate that when multiple nodes contend on the virtual bus, the frame with the lowest numerical CAN ID wins without corruption.
- **Abort Race Matrix**:
  - Test Case A: Abort issued while bus is idle (clean abort, `TCS=0`, `TBS=1`).
  - Test Case B: Abort issued when frame already won arbitration (late abort, frame transmitted, `TCS=1`, `TBS=1`).
  - Test Case C: Abort issued and frame loses arbitration (abort succeeds, `TCS=0`, `TBS=1`, `ALC` captured).
- **Fault Injection Resilience**: Inject bit errors and verify `ECC` capture and error counters (`RXERR`, `TXERR`).

### 5.2 Member 2 (Driver Test Suite)
- **Static Allocator Invariants**: Exhaust frame pool, verify out-of-memory return code, release frames, verify no leaks.
- **Queue Invariants**:
  - FIFO queue: strictly maintains arrival order.
  - Priority queue: strictly sorts by CAN ID priority regardless of insertion order.
- **Abort State Machine Unit Tests**:
  - Simulate mock SJA1000 returning `TCS=1` during abort pending (verify frame marked sent, no duplicate transmission).
  - Simulate mock SJA1000 returning `TCS=0` and `TBS=1` during abort pending (verify frame preserved in queue, high-priority frame sent).
  - Rapid concurrent enqueue under mock interrupt bursts.

---

## 6. How Both Members Begin Working

1. **Inspect Shared Contracts**:
   Both members must carefully read [docs/INTERFACES.md](file:///c:/Users/MAGESH%20ANAND%20U/OneDrive/Desktop/qnx/docs/INTERFACES.md) to understand data structures (`struct can_frame`), HAL signatures, and state machine contracts.
2. **Member 1 (Simulation Track)**:
   - Switch to branch `feature/qemu-simulation`.
   - Setup SJA1000 PeliCAN register structure and virtual bus model under `sim/`.
   - Implement mock bus arbitration and timestamped trace logger.
   - Run simulation unit tests under `tests/sim/`.
3. **Member 2 (Driver Track)**:
   - Switch to branch `feature/can-driver`.
   - Implement `driver/frame_pool.c` and unit test under `tests/driver/`.
   - Implement FIFO and Priority Queue modules with deterministic sorting.
   - Implement `can_tx_core` state machine and abort-race handler using mock HAL.
   - Run driver unit tests under `tests/driver/`.
4. **Peer Review & Integration**:
   - Member 1 reviews Member 2's driver code against hardware timing constraints.
   - Member 2 reviews Member 1's QEMU model against driver HAL expectations.
   - When both test suites pass, propose integration into `main`.
