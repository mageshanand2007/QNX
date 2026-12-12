#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "../../driver/can_types.h"
#include "../../driver/queue.h"

#define TEST_QUEUE_CAPACITY 8

/* ========================================================================= */
/* FIFO Queue Tests                                                          */
/* ========================================================================= */

static void test_fifo_basic_and_invariants(void)
{
    printf("[TEST] FIFO queue ordering and invariants...\n");
    can_fifo_queue_t q;
    can_frame_t *buffer[TEST_QUEUE_CAPACITY];
    can_frame_t frames[TEST_QUEUE_CAPACITY];

    for (size_t i = 0; i < TEST_QUEUE_CAPACITY; i++) {
        memset(&frames[i], 0, sizeof(can_frame_t));
        frames[i].can_id = (uint32_t)(0x100 + i);
    }

    /* Invalid init */
    assert(can_fifo_init(NULL, buffer, TEST_QUEUE_CAPACITY) == CAN_STATUS_ERR_INVALID);
    assert(can_fifo_init(&q, NULL, TEST_QUEUE_CAPACITY) == CAN_STATUS_ERR_INVALID);
    assert(can_fifo_init(&q, buffer, 0) == CAN_STATUS_ERR_INVALID);

    /* Valid init */
    assert(can_fifo_init(&q, buffer, TEST_QUEUE_CAPACITY) == CAN_STATUS_OK);
    assert(can_fifo_is_empty(&q) == true);
    assert(can_fifo_is_full(&q) == false);
    assert(can_fifo_get_count(&q) == 0);
    assert(can_fifo_get_capacity(&q) == TEST_QUEUE_CAPACITY);
    assert(can_fifo_pop(&q) == NULL);
    assert(can_fifo_peek(&q) == NULL);

    /* Push until full */
    for (size_t i = 0; i < TEST_QUEUE_CAPACITY; i++) {
        assert(can_fifo_push(&q, &frames[i]) == CAN_STATUS_OK);
        assert(can_fifo_get_count(&q) == (i + 1));
    }
    assert(can_fifo_is_full(&q) == true);
    assert(can_fifo_push(&q, &frames[0]) == CAN_STATUS_ERR_FULL);

    /* Pop all and verify exact FIFO arrival order */
    for (size_t i = 0; i < TEST_QUEUE_CAPACITY; i++) {
        can_frame_t *peeked = can_fifo_peek(&q);
        assert(peeked == &frames[i]);
        assert(peeked->can_id == (uint32_t)(0x100 + i));

        can_frame_t *popped = can_fifo_pop(&q);
        assert(popped == &frames[i]);
        assert(popped->can_id == (uint32_t)(0x100 + i));
    }
    assert(can_fifo_is_empty(&q) == true);
    assert(can_fifo_pop(&q) == NULL);

    /* Circular wrap-around test */
    for (size_t cycle = 0; cycle < 20; cycle++) {
        assert(can_fifo_push(&q, &frames[0]) == CAN_STATUS_OK);
        assert(can_fifo_push(&q, &frames[1]) == CAN_STATUS_OK);

        can_frame_t *p0 = can_fifo_pop(&q);
        can_frame_t *p1 = can_fifo_pop(&q);
        assert(p0 == &frames[0]);
        assert(p1 == &frames[1]);
    }
    assert(can_fifo_is_empty(&q) == true);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Priority Queue Tests                                                      */
/* ========================================================================= */

static void test_prio_queue_sorting(void)
{
    printf("[TEST] Priority queue priority-sorting (lowest ID = highest priority)...\n");
    can_prio_queue_t q;
    can_prio_node_t node_buffer[TEST_QUEUE_CAPACITY];
    can_frame_t frames[TEST_QUEUE_CAPACITY];

    /* Setup frames with out-of-order IDs */
    uint32_t ids[TEST_QUEUE_CAPACITY] = { 0x500, 0x120, 0x7FF, 0x010, 0x300, 0x005, 0x640, 0x210 };
    for (size_t i = 0; i < TEST_QUEUE_CAPACITY; i++) {
        memset(&frames[i], 0, sizeof(can_frame_t));
        frames[i].can_id = ids[i];
    }

    assert(can_prio_init(&q, node_buffer, TEST_QUEUE_CAPACITY) == CAN_STATUS_OK);
    assert(can_prio_is_empty(&q) == true);
    assert(can_prio_pop(&q) == NULL);

    /* Push in arbitrary order */
    for (size_t i = 0; i < TEST_QUEUE_CAPACITY; i++) {
        assert(can_prio_push(&q, &frames[i]) == CAN_STATUS_OK);
    }
    assert(can_prio_is_full(&q) == true);
    assert(can_prio_push(&q, &frames[0]) == CAN_STATUS_ERR_FULL);

    /* Pop all and verify monotonically increasing CAN IDs */
    uint32_t prev_id = 0;
    for (size_t i = 0; i < TEST_QUEUE_CAPACITY; i++) {
        can_frame_t *peeked = can_prio_peek(&q);
        assert(peeked != NULL);

        can_frame_t *popped = can_prio_pop(&q);
        assert(popped != NULL);
        assert(popped == peeked);
        assert(popped->can_id >= prev_id);
        prev_id = popped->can_id;
    }

    assert(can_prio_is_empty(&q) == true);
    assert(can_prio_pop(&q) == NULL);

    printf("  -> PASS\n");
}

static void test_prio_queue_tie_breaking(void)
{
    printf("[TEST] Priority queue tie-breaking on identical CAN ID (FIFO preserved)...\n");
    can_prio_queue_t q;
    can_prio_node_t node_buffer[TEST_QUEUE_CAPACITY];

    /* Three frames with identical CAN ID 0x100, but submitted sequentially */
    can_frame_t f1, f2, f3, high_prio, low_prio;
    memset(&f1, 0, sizeof(f1));
    memset(&f2, 0, sizeof(f2));
    memset(&f3, 0, sizeof(f3));
    memset(&high_prio, 0, sizeof(high_prio));
    memset(&low_prio, 0, sizeof(low_prio));

    f1.can_id = 0x100; f1.data[0] = 1;
    f2.can_id = 0x100; f2.data[0] = 2;
    f3.can_id = 0x100; f3.data[0] = 3;

    high_prio.can_id = 0x050; high_prio.data[0] = 0;
    low_prio.can_id  = 0x200; low_prio.data[0] = 4;

    assert(can_prio_init(&q, node_buffer, TEST_QUEUE_CAPACITY) == CAN_STATUS_OK);

    /* Enqueue in order: f1, low_prio, f2, high_prio, f3 */
    assert(can_prio_push(&q, &f1) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &low_prio) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &f2) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &high_prio) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &f3) == CAN_STATUS_OK);

    /* Expected pop order:
     * 1. high_prio (0x050)
     * 2. f1 (0x100, data=1)
     * 3. f2 (0x100, data=2)
     * 4. f3 (0x100, data=3)
     * 5. low_prio (0x200, data=4)
     */
    can_frame_t *p1 = can_prio_pop(&q);
    assert(p1 == &high_prio);

    can_frame_t *p2 = can_prio_pop(&q);
    assert(p2 == &f1 && p2->data[0] == 1);

    can_frame_t *p3 = can_prio_pop(&q);
    assert(p3 == &f2 && p3->data[0] == 2);

    can_frame_t *p4 = can_prio_pop(&q);
    assert(p4 == &f3 && p4->data[0] == 3);

    can_frame_t *p5 = can_prio_pop(&q);
    assert(p5 == &low_prio);

    assert(can_prio_is_empty(&q) == true);

    printf("  -> PASS\n");
}

static void test_prio_queue_mixed_frame_arbitration(void)
{
    printf("[TEST] Priority queue ISO 11898-1 mixed-frame arbitration...\n");
    can_prio_queue_t q;
    can_prio_node_t node_buffer[12];
    assert(can_prio_init(&q, node_buffer, 12u) == CAN_STATUS_OK);

    /* Construct mixed Standard/Extended and Data/RTR frames */
    can_frame_t ext_base001    = { .can_id = 0x00040000u, .can_dlc = 1, .data = {1}, .flags = CAN_FLAG_EXTENDED };
    can_frame_t std_200        = { .can_id = 0x200u,      .can_dlc = 1, .data = {2}, .flags = 0 };
    can_frame_t std_100_data   = { .can_id = 0x100u,      .can_dlc = 1, .data = {3}, .flags = 0 };
    can_frame_t std_100_rtr_a  = { .can_id = 0x100u,      .can_dlc = 0, .data = {4}, .flags = CAN_FLAG_RTR };
    can_frame_t std_100_rtr_b  = { .can_id = 0x100u,      .can_dlc = 0, .data = {5}, .flags = CAN_FLAG_RTR };
    can_frame_t ext_base100    = { .can_id = 0x04000000u, .can_dlc = 1, .data = {6}, .flags = CAN_FLAG_EXTENDED };
    can_frame_t ext_100_data_a = { .can_id = 0x04000001u, .can_dlc = 1, .data = {7}, .flags = CAN_FLAG_EXTENDED };
    can_frame_t ext_100_data_b = { .can_id = 0x04000001u, .can_dlc = 1, .data = {8}, .flags = CAN_FLAG_EXTENDED };
    can_frame_t ext_100_rtr    = { .can_id = 0x04000001u, .can_dlc = 0, .data = {9}, .flags = CAN_FLAG_EXTENDED | CAN_FLAG_RTR };

    /* Comparator invariants */
    assert(can_frame_prio_cmp(&ext_base001, &std_200) < 0);
    assert(can_frame_prio_cmp(&std_100_data, &std_100_rtr_a) < 0);
    assert(can_frame_prio_cmp(&std_100_data, &ext_base100) < 0);
    assert(can_frame_prio_cmp(&std_100_rtr_a, &ext_base100) < 0);
    assert(can_frame_prio_cmp(&ext_100_data_a, &ext_100_rtr) < 0);
    assert(can_frame_prio_cmp(&std_100_rtr_a, &std_100_rtr_b) == 0);
    assert(can_frame_prio_cmp(&ext_100_data_a, &ext_100_data_b) == 0);

    can_frame_t max_ext_rtr = { .can_id = 0x1FFFFFFFu, .can_dlc = 0, .data = {0}, .flags = CAN_FLAG_EXTENDED | CAN_FLAG_RTR };
    assert(can_frame_prio_cmp(&max_ext_rtr, NULL) < 0);
    assert(can_frame_prio_cmp(NULL, &max_ext_rtr) > 0);
    assert(can_frame_prio_cmp(NULL, NULL) == 0);

    /* Push in scrambled order while preserving FIFO pairs (rtr_a before rtr_b, data_a before data_b) */
    assert(can_prio_push(&q, &std_200) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &ext_100_rtr) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &std_100_rtr_a) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &ext_100_data_a) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &ext_base100) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &std_100_data) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &ext_base001) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &std_100_rtr_b) == CAN_STATUS_OK);
    assert(can_prio_push(&q, &ext_100_data_b) == CAN_STATUS_OK);

    /* Expected ISO 11898-1 wire priority + FIFO tie-breaking order */
    assert(can_prio_pop(&q) == &ext_base001);
    assert(can_prio_pop(&q) == &std_100_data);
    assert(can_prio_pop(&q) == &std_100_rtr_a);
    assert(can_prio_pop(&q) == &std_100_rtr_b);
    assert(can_prio_pop(&q) == &ext_base100);
    assert(can_prio_pop(&q) == &ext_100_data_a);
    assert(can_prio_pop(&q) == &ext_100_data_b);
    assert(can_prio_pop(&q) == &ext_100_rtr);
    assert(can_prio_pop(&q) == &std_200);
    assert(can_prio_is_empty(&q) == true);

    printf("  -> PASS\n");
}

int main(void)
{
    printf("=== Starting Queue Unit Tests ===\n");
    test_fifo_basic_and_invariants();
    test_prio_queue_sorting();
    test_prio_queue_tie_breaking();
    test_prio_queue_mixed_frame_arbitration();
    printf("=== All Queue Unit Tests PASSED ===\n");
    return 0;
}
