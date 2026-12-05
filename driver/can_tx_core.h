#ifndef CAN_TX_CORE_H
#define CAN_TX_CORE_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "sja1000_hal.h"
#include "can_types.h"
#include "frame_pool.h"
#include "queue.h"

#define CAN_TX_CORE_MAX_FRAMES 64

/**
 * @brief States of the TX core hardware buffer & abort race machine.
 */
typedef enum {
    CAN_TX_STATE_IDLE          = 0, /**< SJA1000 TX buffer empty, driver idle */
    CAN_TX_STATE_TRANSMITTING  = 1, /**< Frame in SJA1000 buffer, transmitting */
    CAN_TX_STATE_ABORT_PENDING = 2  /**< CMR.AT issued, awaiting hardware resolution */
} can_tx_state_t;

/**
 * @brief Portable CAN TX Core Context.
 */
typedef struct can_tx_core {
    sja1000_hal_t       hal;
    can_tx_policy_t     policy;
    can_tx_state_t      state;

    /* Static Memory Pool */
    frame_pool_t        pool;

    /* Queue Structures */
    can_fifo_queue_t    fifo_queue;
    can_frame_t        *fifo_slots[CAN_TX_CORE_MAX_FRAMES];

    can_prio_queue_t    prio_queue;
    can_prio_node_t     prio_nodes[CAN_TX_CORE_MAX_FRAMES];

    /* Active hardware frame tracking */
    can_frame_t        *hw_frame;
    uint64_t            hw_frame_seq;

    /* Callback registration */
    can_tx_callback_t   callback;
    void               *callback_user_data;

    /* Diagnostics & Telemetry Statistics */
    can_tx_stats_t      stats;
} can_tx_core_t;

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

/**
 * @brief Watchdog check for a stalled CMR.AT abort (decided: 10 ms virtual time).
 *        If the abort has not resolved within 10000 us, perform soft recovery
 *        (clean-abort semantics) and increment watchdog_resets.
 * @return CAN_STATUS_OK if no recovery needed or recovery succeeded.
 */
can_status_t can_tx_watchdog_check(can_tx_core_t *core, uint64_t elapsed_us);

#endif /* CAN_TX_CORE_H */
