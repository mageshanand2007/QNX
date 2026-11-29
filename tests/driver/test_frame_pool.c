#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "../../driver/can_types.h"
#include "../../driver/frame_pool.h"

#define TEST_POOL_CAPACITY 8
static uint8_t g_pool_buffer[1024];

static void test_initialization_validation(void)
{
    printf("[TEST] Frame pool initialization validation...\n");
    frame_pool_t pool;

    /* NULL pool */
    assert(frame_pool_init(NULL, g_pool_buffer, sizeof(g_pool_buffer), TEST_POOL_CAPACITY) == CAN_STATUS_ERR_INVALID);

    /* NULL buffer */
    assert(frame_pool_init(&pool, NULL, sizeof(g_pool_buffer), TEST_POOL_CAPACITY) == CAN_STATUS_ERR_INVALID);

    /* Zero capacity */
    assert(frame_pool_init(&pool, g_pool_buffer, sizeof(g_pool_buffer), 0) == CAN_STATUS_ERR_INVALID);

    /* Insufficient buffer size */
    size_t min_bytes = sizeof(frame_slot_t) * TEST_POOL_CAPACITY;
    assert(frame_pool_init(&pool, g_pool_buffer, min_bytes - 1, TEST_POOL_CAPACITY) == CAN_STATUS_ERR_INVALID);

    /* Valid initialization */
    assert(frame_pool_init(&pool, g_pool_buffer, sizeof(g_pool_buffer), TEST_POOL_CAPACITY) == CAN_STATUS_OK);
    assert(frame_pool_get_capacity(&pool) == TEST_POOL_CAPACITY);
    assert(frame_pool_get_free_count(&pool) == TEST_POOL_CAPACITY);
    assert(frame_pool_is_empty(&pool) == true);
    assert(frame_pool_is_full(&pool) == false);

    printf("  -> PASS\n");
}

static void test_exhaustion_and_reclamation(void)
{
    printf("[TEST] Frame pool exhaustion and reclamation...\n");
    frame_pool_t pool;
    assert(frame_pool_init(&pool, g_pool_buffer, sizeof(g_pool_buffer), TEST_POOL_CAPACITY) == CAN_STATUS_OK);

    can_frame_t *allocated[TEST_POOL_CAPACITY];

    /* Exhaust pool */
    for (size_t i = 0; i < TEST_POOL_CAPACITY; i++) {
        allocated[i] = frame_pool_alloc(&pool);
        assert(allocated[i] != NULL);
        assert(frame_pool_get_free_count(&pool) == (TEST_POOL_CAPACITY - 1 - i));
        allocated[i]->can_id = (uint32_t)(0x100 + i);
    }

    assert(frame_pool_is_full(&pool) == true);
    assert(frame_pool_is_empty(&pool) == false);

    /* Out of memory allocation attempt */
    can_frame_t *oom_frame = frame_pool_alloc(&pool);
    assert(oom_frame == NULL);

    /* Release all frames */
    for (size_t i = 0; i < TEST_POOL_CAPACITY; i++) {
        assert(frame_pool_free(&pool, allocated[i]) == CAN_STATUS_OK);
        assert(frame_pool_get_free_count(&pool) == (i + 1));
    }

    assert(frame_pool_is_empty(&pool) == true);
    assert(frame_pool_is_full(&pool) == false);
    assert(frame_pool_get_free_count(&pool) == TEST_POOL_CAPACITY);

    /* Re-allocate after complete release (verify no memory leaks or dead slots) */
    for (size_t i = 0; i < TEST_POOL_CAPACITY; i++) {
        allocated[i] = frame_pool_alloc(&pool);
        assert(allocated[i] != NULL);
    }
    assert(frame_pool_is_full(&pool) == true);

    for (size_t i = 0; i < TEST_POOL_CAPACITY; i++) {
        assert(frame_pool_free(&pool, allocated[i]) == CAN_STATUS_OK);
    }
    assert(frame_pool_is_empty(&pool) == true);

    printf("  -> PASS\n");
}

static void test_free_guards_and_edge_cases(void)
{
    printf("[TEST] Frame pool free guards & edge cases...\n");
    frame_pool_t pool;
    assert(frame_pool_init(&pool, g_pool_buffer, sizeof(g_pool_buffer), TEST_POOL_CAPACITY) == CAN_STATUS_OK);

    can_frame_t *f1 = frame_pool_alloc(&pool);
    assert(f1 != NULL);

    /* NULL checks */
    assert(frame_pool_free(NULL, f1) == CAN_STATUS_ERR_INVALID);
    assert(frame_pool_free(&pool, NULL) == CAN_STATUS_ERR_INVALID);

    /* Free valid frame */
    assert(frame_pool_free(&pool, f1) == CAN_STATUS_OK);

    /* Double free check */
    assert(frame_pool_free(&pool, f1) == CAN_STATUS_ERR_INVALID);

    /* Foreign pointer outside pool */
    can_frame_t foreign_frame;
    memset(&foreign_frame, 0, sizeof(foreign_frame));
    assert(frame_pool_free(&pool, &foreign_frame) == CAN_STATUS_ERR_INVALID);

    /* Interior pointer misalignment */
    can_frame_t *f2 = frame_pool_alloc(&pool);
    assert(f2 != NULL);
    uint8_t *misaligned = ((uint8_t *)f2) + 1;
    assert(frame_pool_free(&pool, (can_frame_t *)misaligned) == CAN_STATUS_ERR_INVALID);
    assert(frame_pool_free(&pool, f2) == CAN_STATUS_OK);

    printf("  -> PASS\n");
}

int main(void)
{
    printf("=== Starting Frame Pool Unit Tests ===\n");
    test_initialization_validation();
    test_exhaustion_and_reclamation();
    test_free_guards_and_edge_cases();
    printf("=== All Frame Pool Unit Tests PASSED ===\n");
    return 0;
}
