#ifndef QUEUE_H
#define QUEUE_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "can_types.h"

/* ========================================================================= */
/* FIFO Queue Interface                                                      */
/* ========================================================================= */

/**
 * @brief Circular FIFO queue for CAN frames.
 */
typedef struct can_fifo_queue {
    can_frame_t **slots;
    size_t        capacity;
    size_t        head;
    size_t        tail;
    size_t        count;
} can_fifo_queue_t;

/**
 * @brief Initialize a FIFO queue with a caller-provided pointer array.
 * @param q Pointer to FIFO queue structure.
 * @param slot_buffer Array of can_frame_t* pointers of length capacity.
 * @param capacity Maximum number of frame pointers the queue can hold.
 * @return CAN_STATUS_OK on success, or CAN_STATUS_ERR_INVALID.
 */
can_status_t can_fifo_init(can_fifo_queue_t *q,
                           can_frame_t     **slot_buffer,
                           size_t            capacity);

/**
 * @brief Push a frame pointer to the back of the FIFO queue (O(1)).
 */
can_status_t can_fifo_push(can_fifo_queue_t *q, can_frame_t *frame);

/**
 * @brief Pop the oldest frame pointer from the front of the FIFO queue (O(1)).
 * @return Pointer to can_frame_t, or NULL if queue is empty.
 */
can_frame_t *can_fifo_pop(can_fifo_queue_t *q);

/**
 * @brief Peek at the front frame pointer without removing it (O(1)).
 * @return Pointer to can_frame_t, or NULL if queue is empty.
 */
can_frame_t *can_fifo_peek(const can_fifo_queue_t *q);

/**
 * @brief Get current item count in FIFO queue.
 */
size_t can_fifo_get_count(const can_fifo_queue_t *q);

/**
 * @brief Get maximum capacity of FIFO queue.
 */
size_t can_fifo_get_capacity(const can_fifo_queue_t *q);

/**
 * @brief Check if FIFO queue is empty.
 */
bool can_fifo_is_empty(const can_fifo_queue_t *q);

/**
 * @brief Check if FIFO queue is full.
 */
bool can_fifo_is_full(const can_fifo_queue_t *q);


/* ========================================================================= */
/* Priority Queue Interface                                                  */
/* ========================================================================= */

/**
 * @brief Node in the priority queue tracking frame and FIFO arrival sequence.
 */
typedef struct can_prio_node {
    can_frame_t *frame;
    uint64_t     seq;
} can_prio_node_t;

/**
 * @brief Deterministic binary min-heap priority queue.
 * Orders frames by ISO 11898-1 arbitration priority via can_frame_prio_cmp()
 * (Standard Data > Standard RTR > Extended of equal base ID, ascending ID wins).
 * Resolves identical arbitration keys by FIFO arrival sequence.
 */
typedef struct can_prio_queue {
    can_prio_node_t *nodes;
    size_t           capacity;
    size_t           count;
    uint64_t         next_seq;
} can_prio_queue_t;

/**
 * @brief Compute 32-bit ISO 11898-1 arbitration key (lower = higher bus priority).
 * Layout: [31:21] 11-bit base ID, [20] RTR/SRR, [19] IDE, [18:1] 18-bit ext ID, [0] ext RTR.
 */
uint32_t can_frame_arb_key(const can_frame_t *frame);

/**
 * @brief Compare arbitration priority of two CAN frames per ISO 11898-1.
 * A NULL frame is ordered below every real frame, so it never preempts.
 * @return -1 if a has higher priority than b, +1 if lower, 0 if equal.
 */
int can_frame_prio_cmp(const can_frame_t *a, const can_frame_t *b);

/**
 * @brief Initialize a priority queue with a caller-provided node array.
 * @param q Pointer to priority queue structure.
 * @param node_buffer Array of can_prio_node_t of length capacity.
 * @param capacity Maximum number of frames the queue can hold.
 * @return CAN_STATUS_OK on success, or CAN_STATUS_ERR_INVALID.
 */
can_status_t can_prio_init(can_prio_queue_t *q,
                           can_prio_node_t  *node_buffer,
                           size_t            capacity);

/**
 * @brief Push a frame pointer into the priority queue (bounded O(log N)).
 * Automatically assigns next monotonic arrival sequence number.
 */
can_status_t can_prio_push(can_prio_queue_t *q, can_frame_t *frame);

/**
 * @brief Push a frame pointer with an explicit sequence number.
 * Used when re-queueing an aborted frame to preserve its original arrival order.
 */
can_status_t can_prio_push_with_seq(can_prio_queue_t *q,
                                    can_frame_t     *frame,
                                    uint64_t         seq);

/**
 * @brief Pop the highest ISO 11898-1 arbitration priority frame from the queue (bounded O(log N)).
 * Also optionally outputs the frame's sequence number if out_seq != NULL.
 * @return Pointer to can_frame_t, or NULL if queue is empty.
 */
can_frame_t *can_prio_pop_with_seq(can_prio_queue_t *q, uint64_t *out_seq);

/**
 * @brief Pop the highest ISO 11898-1 arbitration priority frame from the queue.
 * @return Pointer to can_frame_t, or NULL if queue is empty.
 */
can_frame_t *can_prio_pop(can_prio_queue_t *q);

/**
 * @brief Peek at the highest priority frame without removing it (O(1)).
 * @return Pointer to can_frame_t, or NULL if queue is empty.
 */
can_frame_t *can_prio_peek(const can_prio_queue_t *q);

/**
 * @brief Peek at the highest priority frame and its sequence number.
 */
can_frame_t *can_prio_peek_with_seq(const can_prio_queue_t *q, uint64_t *out_seq);

/**
 * @brief Get current item count in priority queue.
 */
size_t can_prio_get_count(const can_prio_queue_t *q);

/**
 * @brief Get maximum capacity of priority queue.
 */
size_t can_prio_get_capacity(const can_prio_queue_t *q);

/**
 * @brief Check if priority queue is empty.
 */
bool can_prio_is_empty(const can_prio_queue_t *q);

/**
 * @brief Check if priority queue is full.
 */
bool can_prio_is_full(const can_prio_queue_t *q);

#endif /* QUEUE_H */
