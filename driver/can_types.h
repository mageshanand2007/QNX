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
    uint32_t watchdog_resets;       /**< CMR.AT hangs recovered via soft reset */
    uint64_t max_queue_latency_us;
} can_tx_stats_t;

#endif /* CAN_TYPES_H */
