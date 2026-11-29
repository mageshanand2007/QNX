#ifndef FRAME_POOL_H
#define FRAME_POOL_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "can_types.h"

/**
 * @brief Internal descriptor for a frame storage slot.
 */
typedef struct frame_slot {
    can_frame_t frame;
    size_t      next_free;
    bool        is_allocated;
} frame_slot_t;

/**
 * @brief Static frame pool control structure.
 */
typedef struct frame_pool {
    frame_slot_t *slots;
    size_t        capacity;
    size_t        free_count;
    size_t        free_head;
} frame_pool_t;

/**
 * @brief Calculate the minimum memory buffer size required for a pool of given capacity.
 * @param capacity Maximum number of frames the pool can store.
 * @return Size in bytes required for the buffer.
 */
size_t frame_pool_calc_buffer_size(size_t capacity);

/**
 * @brief Initialize a static frame pool within a caller-provided memory buffer.
 * @param pool Pointer to frame pool structure to initialize.
 * @param buffer Pointer to contiguous static memory buffer.
 * @param buffer_size Size of the buffer in bytes.
 * @param capacity Maximum number of frames to support in this pool.
 * @return CAN_STATUS_OK on success, or CAN_STATUS_ERR_INVALID on invalid arguments or insufficient buffer size.
 */
can_status_t frame_pool_init(frame_pool_t *pool,
                             void         *buffer,
                             size_t        buffer_size,
                             size_t        capacity);

/**
 * @brief Allocate a CAN frame from the pool (deterministic O(1)).
 * @param pool Pointer to initialized frame pool.
 * @return Pointer to allocated can_frame_t, or NULL if the pool is exhausted.
 */
can_frame_t *frame_pool_alloc(frame_pool_t *pool);

/**
 * @brief Release an allocated CAN frame back to the pool (deterministic O(1)).
 * @param pool Pointer to initialized frame pool.
 * @param frame Pointer to frame previously returned by frame_pool_alloc.
 * @return CAN_STATUS_OK on success, or CAN_STATUS_ERR_INVALID if pointer is out of range or not allocated.
 */
can_status_t frame_pool_free(frame_pool_t *pool, can_frame_t *frame);

/**
 * @brief Return total capacity of the pool.
 */
size_t frame_pool_get_capacity(const frame_pool_t *pool);

/**
 * @brief Return number of free slots remaining.
 */
size_t frame_pool_get_free_count(const frame_pool_t *pool);

/**
 * @brief Check if pool is completely full (zero free slots).
 */
bool frame_pool_is_full(const frame_pool_t *pool);

/**
 * @brief Check if pool is completely empty (all slots free).
 */
bool frame_pool_is_empty(const frame_pool_t *pool);

#endif /* FRAME_POOL_H */
