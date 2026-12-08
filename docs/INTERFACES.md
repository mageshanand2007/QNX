# INTERFACES.md — Shared Architecture Contracts & API Specifications

> **STATUS**: Binding Interface Contract between **Member 1 (Simulation)** and **Member 2 (Driver)**.  
> **RULE**: Neither member may unilaterally modify this file. Any proposed change requires formal review and consensus. Undecided details are explicitly labeled `[OPEN]`.

---

## 1. Hardware Abstraction Layer (HAL) Contract

To ensure strict decoupling between the portable C driver and the QEMU simulation environment, all hardware register operations occur through a standardized, mockable function pointer interface.

### 1.1 SJA1000 Register Access Signatures
```c
#ifndef SJA1000_HAL_H
#define SJA1000_HAL_H

#include <stdint.h>
#include <stdbool.h>

/**
 * @brief Function pointer for reading an SJA1000 8-bit register.
 * @param user_ctx Opaque pointer to target context (e.g. QEMU device state or MMIO base).
 * @param reg_offset SJA1000 register address (0x00 - 0x1F in PeliCAN mode).
 * @return 8-bit register value.
 */
typedef uint8_t (*sja1000_read_fn)(void *user_ctx, uint8_t reg_offset);

/**
 * @brief Function pointer for writing an SJA1000 8-bit register.
 * @param user_ctx Opaque pointer to target context.
 * @param reg_offset SJA1000 register address (0x00 - 0x1F in PeliCAN mode).
 * @param val 8-bit value to write.
 */
typedef void (*sja1000_write_fn)(void *user_ctx, uint8_t reg_offset, uint8_t val);

/**
 * @brief Hardware Abstraction Layer descriptor passed to driver core.
 */
typedef struct sja1000_hal {
    void            *user_ctx;
    sja1000_read_fn  read_reg;
    sja1000_write_fn write_reg;
} sja1000_hal_t;

#endif /* SJA1000_HAL_H */
```

### 1.2 Undecided Hardware Access Details
- `[OPEN - Register Stride & Alignment]`: In real hardware, SJA1000 registers may be memory-mapped on 8-bit, 16-bit, or 32-bit boundaries (e.g. offset `reg * 4`).
  - *Agreed Baseline*: `reg_offset` represents the raw register index `0x00` through `0x1F`. The platform-specific `read_reg`/`write_reg` wrapper handles any bus alignment or stride internally.

---

## 2. Canonical SJA1000 PeliCAN Register Definitions

Per the Philips/NXP SJA1000 datasheet, register addresses and bitfields in **PeliCAN Mode** are defined as follows:

| Address | Symbol | Name | Bitfield Definitions |
|---|---|---|---|
| `0x00` | `MOD` | Mode Register | `[0]` RM (Reset Mode), `[1]` LOM (Listen Only), `[2]` STM (Self Test), `[3]` AFM (Acceptance Filter Mode) |
| `0x01` | `CMR` | Command Register | `[0]` TR (Transmit Request), `[1]` AT (Abort Transmission), `[2]` RRB (Release RX Buffer), `[3]` CDO (Clear Data Overrun), `[4]` SRR (Self Reception Request) |
| `0x02` | `SR`  | Status Register | `[0]` RBS (Receive Buffer Status), `[1]` DOS (Data Overrun Status), `[2]` TBS (Transmit Buffer Status: 1=Released, 0=Locked), `[3]` TCS (Transmission Complete Status: 1=Complete, 0=Incomplete), `[4]` RS (Receive Status), `[5]` TS (Transmit Status), `[6]` ES (Error Status), `[7]` BS (Bus Status: 1=Bus Off) |
| `0x03` | `IR`  | Interrupt Register | `[0]` RI (Receive), `[1]` TI (Transmit: TBS becomes 1), `[2]` EI (Error Warning), `[3]` DOI (Data Overrun), `[4]` WUI (Wake-Up), `[5]` EPI (Error Passive), `[6]` ALI (Arbitration Lost), `[7]` BEI (Bus Error) |
| `0x04` | `IER` | Interrupt Enable | Matches bit positions of `IR` register |
| `0x06` | `BTR0`| Bus Timing 0 | `[5:0]` BRP (Baud Rate Prescaler), `[7:6]` SJW (Synchronization Jump Width) |
| `0x07` | `BTR1`| Bus Timing 1 | `[3:0]` TSEG1, `[6:4]` TSEG2, `[7]` SAM (Sampling) |
| `0x08` | `OCR` | Output Control | Pin configuration for TX0/TX1 |
| `0x0B` | `ALC` | Arbitration Lost Capture | `[4:0]` Bit position where arbitration was lost |
| `0x0C` | `ECC` | Error Code Capture | `[4:0]` Segment code, `[5]` Direction (1=TX, 0=RX), `[7:6]` Error type |
| `0x0E` | `RXERR`| RX Error Counter | `[7:0]` RX error count |
| `0x0F` | `TXERR`| TX Error Counter | `[7:0]` TX error count |
| `0x10`-`0x1C` | `TXB` | Transmit Buffer Window | 13-byte transmit buffer layout (Frame Info, ID, Data) |

### 2.1 SJA1000 Transmit Buffer Layout (PeliCAN)
- **Standard Frame (11-bit ID)**:
  - Byte 0 (`0x10`): Frame Info (`[7]` EFF=0, `[6]` RTR, `[3:0]` DLC=0..8)
  - Byte 1 (`0x11`): Identifier bits `[10:3]`
  - Byte 2 (`0x12`): Identifier bits `[2:0]` in `[7:5]`, `[4:0]` unused
  - Byte 3-10 (`0x13`-`0x1A`): Data bytes 0 to 7 (up to DLC)
- **Extended Frame (29-bit ID)**:
  - Byte 0 (`0x10`): Frame Info (`[7]` EFF=1, `[6]` RTR, `[3:0]` DLC=0..8)
  - Byte 1 (`0x11`): Identifier bits `[28:21]`
  - Byte 2 (`0x12`): Identifier bits `[20:13]`
  - Byte 3 (`0x13`): Identifier bits `[12:5]`
  - Byte 4 (`0x14`): Identifier bits `[4:0]` in `[7:3]`, `[2:0]` unused
  - Byte 5-12 (`0x15`-`0x1C`): Data bytes 0 to 7 (up to DLC)

---

## 3. Shared Driver Data Structures & Enums

```c
#ifndef CAN_TYPES_H
#define CAN_TYPES_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

/**
 * @brief CAN Frame Flags.
 */
#define CAN_FLAG_EXTENDED   (1u << 0)  /**< 29-bit Extended Frame Format (EFF) */
#define CAN_FLAG_RTR        (1u << 1)  /**< Remote Transmission Request (RTR) */

/**
 * @brief Canonical CAN Frame Data Structure.
 */
typedef struct can_frame {
    uint32_t can_id;         /**< 11-bit standard or 29-bit extended ID */
    uint8_t  can_dlc;        /**< Payload length (0 to 8 bytes) */
    uint8_t  data[8];        /**< Message payload */
    uint32_t flags;          /**< Bitmask of CAN_FLAG_* */
    uint64_t timestamp_us;   /**< Microsecond timestamp (set on enqueue / trace) */
} can_frame_t;

/**
 * @brief Status return codes for all driver operations.
 */
typedef enum {
    CAN_STATUS_OK           =  0,  /**< Operation successful */
    CAN_STATUS_ERR_BUSY     = -1,  /**< Hardware or resource busy */
    CAN_STATUS_ERR_FULL     = -2,  /**< Queue or frame pool exhausted */
    CAN_STATUS_ERR_EMPTY    = -3,  /**< Queue empty */
    CAN_STATUS_ERR_INVALID  = -4,  /**< Invalid argument or parameter */
    CAN_STATUS_ERR_TIMEOUT  = -5,  /**< Hardware response timed out */
    CAN_STATUS_ERR_HW       = -6   /**< Hardware error flag detected */
} can_status_t;

/**
 * @brief Supported Transmit Scheduling Policies.
 */
typedef enum {
    CAN_TX_POLICY_FIFO        = 0, /**< Pure First-In-First-Out */
    CAN_TX_POLICY_PRIO        = 1, /**< Priority Queue (No hardware abort) */
    CAN_TX_POLICY_PRIO_ABORT  = 2  /**< Priority Queue with Preemptive Abort */
} can_tx_policy_t;

/**
 * @brief Driver Core Event Notification Types.
 */
typedef enum {
    CAN_TX_EVENT_COMPLETE     = 0, /**< Frame successfully transmitted on bus */
    CAN_TX_EVENT_ABORTED      = 1, /**< Pending frame aborted from buffer & held in queue */
    CAN_TX_EVENT_ERROR        = 2  /**< Transmission failed or arbitration lost */
} can_tx_event_t;

/**
 * @brief Transmission completion callback.
 * @param frame Pointer to the frame that experienced the event.
 * @param event Event type (complete, aborted, error).
 * @param user_data User-supplied callback context.
 */
typedef void (*can_tx_callback_t)(const can_frame_t *frame, can_tx_event_t event, void *user_data);

/**
 * @brief Driver Performance & Diagnostics Statistics.
 */
typedef struct can_tx_stats {
    uint32_t frames_enqueued;
    uint32_t frames_transmitted;
    uint32_t abort_requests_issued;
    uint32_t aborts_successful;      /**< SR.TBS=1 and SR.TCS=0 */
    uint32_t aborts_too_late;        /**< SR.TBS=1 and SR.TCS=1 */
    uint32_t arbitration_losses;
    uint32_t pool_exhaustion_count;
    uint32_t watchdog_resets;      /**< CMR.AT hangs recovered via soft reset */
    uint64_t max_queue_latency_us;
} can_tx_stats_t;

#endif /* CAN_TYPES_H */
```

---

## 4. Driver TX Core Public API Contract (Member 2)

```c
#ifndef CAN_TX_CORE_H
#define CAN_TX_CORE_H

#include "sja1000_hal.h"
#include "can_types.h"

/* Forward declaration of core context */
typedef struct can_tx_core can_tx_core_t;

/**
 * @brief Initialize the CAN TX core engine.
 * @param core Pointer to uninitialized core context structure.
 * @param hal Pointer to configured HAL function pointers.
 * @param policy Desired transmission policy (FIFO, PRIO, PRIO_ABORT).
 * @param pool_mem Static memory buffer for frame pool allocator.
 * @param pool_size Size in bytes of pool_mem buffer.
 * @return CAN_STATUS_OK on success, or error code.
 */
can_status_t can_tx_core_init(can_tx_core_t       *core,
                              const sja1000_hal_t *hal,
                              can_tx_policy_t      policy,
                              void                *pool_mem,
                              size_t               pool_size);

/**
 * @brief Submit a CAN frame for transmission according to active policy.
 * @param core Pointer to initialized core.
 * @param frame Frame to transmit (copied into internal static pool).
 * @return CAN_STATUS_OK if enqueued or loaded to hardware; CAN_STATUS_ERR_FULL if pool exhausted.
 */
can_status_t can_tx_enqueue(can_tx_core_t *core, const can_frame_t *frame);

/**
 * @brief SJA1000 Interrupt Service Routine entry point.
 * Must be called when the SJA1000 asserts its interrupt line.
 * Handles IR.TI (Transmit Interrupt), arbitration lost, and abort resolution.
 * @param core Pointer to initialized core.
 */
void can_tx_irq_handler(can_tx_core_t *core);

/**
 * @brief Register a callback for transmission completion/abort events.
 */
void can_tx_register_callback(can_tx_core_t    *core,
                              can_tx_callback_t callback,
                              void             *user_data);

/**
 * @brief Retrieve current driver telemetry and abort statistics.
 */
can_status_t can_tx_get_stats(const can_tx_core_t *core, can_tx_stats_t *stats);

#endif /* CAN_TX_CORE_H */
```

---

## 5. Simulation Interface & Telemetry Hooks (Member 1)

### 5.1 Virtual CAN Bus Packet Format
For communication between the simulated SJA1000 and the virtual bus arbiter/injector:
```c
typedef struct sim_can_bus_packet {
    uint32_t sender_node_id;    /**< Virtual node ID (e.g. 0=SJA1000, 1=Injector) */
    uint64_t sim_timestamp_ns;  /**< Nanosecond simulation time */
    can_frame_t frame;          /**< The CAN frame payload */
} sim_can_bus_packet_t;
```

### 5.2 Simulation Trace Event Types
Every simulated bus transaction is logged for comparative analysis:
1. `EV_QUEUE_SUBMIT`: Frame submitted to software driver.
2. `EV_HW_LOAD`: Frame written into SJA1000 `TXB` buffer (`CMR.TR` asserted).
3. `EV_BUS_ARB_START`: Node begins transmitting SOF on the virtual bus.
4. `EV_BUS_ARB_LOST`: SJA1000 lost arbitration at bit position recorded in `ALC`.
5. `EV_ABORT_ISSUED`: Driver wrote `CMR.AT = 1`.
6. `EV_ABORT_RESOLVED_CLEAN`: SJA1000 released buffer (`TBS=1`, `TCS=0`).
7. `EV_ABORT_RESOLVED_LATE`: SJA1000 completed transmission before abort (`TBS=1`, `TCS=1`).
8. `EV_TX_ACK`: Frame successfully broadcast and acknowledged on bus.

---

## 6. Decided Items (resolved 2026-12-05, senior expert review)

The following items were previously `[OPEN]` and are now decided. Rationale recorded for auditability.

1. `[DECIDED - Priority Tie-Breaking Policy]`: Identical CAN IDs preserve FIFO arrival order (stable sort by enqueue sequence). Rationale: deterministic, matches ISO 11898 priority semantics where ID is the sole priority key; FIFO is the natural secondary key.
2. `[DECIDED - Default Static Pool Depth]`: 64 `can_frame_t` slots (~2 KB). Rationale: high burst tolerance for the paired 7-frame workload plus background contention; still statically bounded and cache-friendly on QNX.
3. `[DECIDED - Hardware Watchdog / Abort Hang Recovery]`: If `TBS` does not assert within 10 ms of virtual time after `CMR.AT`, perform soft reset (`MOD.RM = 1`) and re-initialise the TX buffer, incrementing a `watchdog_resets` counter in telemetry. Rationale: prevents permanent stall under bus-off; 10 ms is >> worst-case arbitration at 500 kbps.
4. `[DECIDED - QEMU Bus Backend]`: Self-contained virtual CAN bus hub inside QEMU (no SocketCAN/vcan). Rationale: cross-platform Windows/Linux execution without kernel modules; matches the existing patched `can-bus` object.
