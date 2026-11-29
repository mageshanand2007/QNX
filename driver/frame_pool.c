#include "frame_pool.h"

#define FRAME_POOL_ALIGNMENT sizeof(uint64_t)
#define FRAME_POOL_INVALID_INDEX ((size_t)-1)

size_t frame_pool_calc_buffer_size(size_t capacity)
{
    if (capacity == 0) {
        return 0;
    }
    return (sizeof(frame_slot_t) * capacity) + FRAME_POOL_ALIGNMENT;
}

can_status_t frame_pool_init(frame_pool_t *pool,
                             void         *buffer,
                             size_t        buffer_size,
                             size_t        capacity)
{
    if (pool == NULL || buffer == NULL || capacity == 0) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Align buffer to 8-byte boundary */
    uintptr_t raw_addr = (uintptr_t)buffer;
    uintptr_t align_mask = (uintptr_t)(FRAME_POOL_ALIGNMENT - 1);
    uintptr_t aligned_addr = (raw_addr + align_mask) & ~align_mask;
    size_t padding = (size_t)(aligned_addr - raw_addr);

    size_t required_bytes = sizeof(frame_slot_t) * capacity;
    if (buffer_size < (padding + required_bytes)) {
        return CAN_STATUS_ERR_INVALID;
    }

    pool->slots = (frame_slot_t *)aligned_addr;
    pool->capacity = capacity;
    pool->free_count = capacity;
    pool->free_head = 0;

    for (size_t i = 0; i < capacity; i++) {
        pool->slots[i].is_allocated = false;
        pool->slots[i].next_free = (i + 1 < capacity) ? (i + 1) : FRAME_POOL_INVALID_INDEX;

        pool->slots[i].frame.can_id = 0;
        pool->slots[i].frame.can_dlc = 0;
        pool->slots[i].frame.flags = 0;
        pool->slots[i].frame.timestamp_us = 0;
        for (size_t b = 0; b < 8; b++) {
            pool->slots[i].frame.data[b] = 0;
        }
    }

    return CAN_STATUS_OK;
}

can_frame_t *frame_pool_alloc(frame_pool_t *pool)
{
    if (pool == NULL || pool->free_count == 0 || pool->free_head == FRAME_POOL_INVALID_INDEX) {
        return NULL;
    }

    size_t idx = pool->free_head;
    if (idx >= pool->capacity) {
        return NULL;
    }

    frame_slot_t *slot = &pool->slots[idx];
    pool->free_head = slot->next_free;
    slot->next_free = FRAME_POOL_INVALID_INDEX;
    slot->is_allocated = true;
    pool->free_count--;

    return &slot->frame;
}

can_status_t frame_pool_free(frame_pool_t *pool, can_frame_t *frame)
{
    if (pool == NULL || frame == NULL || pool->slots == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Compute offset of frame within frame_slot_t */
    size_t frame_offset = offsetof(frame_slot_t, frame);
    uintptr_t frame_addr = (uintptr_t)frame;
    if (frame_addr < frame_offset) {
        return CAN_STATUS_ERR_INVALID;
    }

    uintptr_t slot_addr = frame_addr - frame_offset;
    uintptr_t base_addr = (uintptr_t)pool->slots;
    uintptr_t end_addr = base_addr + (sizeof(frame_slot_t) * pool->capacity);

    /* Boundary check */
    if (slot_addr < base_addr || slot_addr >= end_addr) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Stride / alignment check */
    uintptr_t diff = slot_addr - base_addr;
    if ((diff % sizeof(frame_slot_t)) != 0) {
        return CAN_STATUS_ERR_INVALID;
    }

    size_t idx = (size_t)(diff / sizeof(frame_slot_t));
    frame_slot_t *slot = &pool->slots[idx];

    /* Double free check */
    if (!slot->is_allocated) {
        return CAN_STATUS_ERR_INVALID;
    }

    slot->is_allocated = false;
    slot->next_free = pool->free_head;
    pool->free_head = idx;
    pool->free_count++;

    return CAN_STATUS_OK;
}

size_t frame_pool_get_capacity(const frame_pool_t *pool)
{
    return (pool != NULL) ? pool->capacity : 0;
}

size_t frame_pool_get_free_count(const frame_pool_t *pool)
{
    return (pool != NULL) ? pool->free_count : 0;
}

bool frame_pool_is_full(const frame_pool_t *pool)
{
    return (pool != NULL) && (pool->free_count == 0);
}

bool frame_pool_is_empty(const frame_pool_t *pool)
{
    return (pool != NULL) && (pool->free_count == pool->capacity);
}
