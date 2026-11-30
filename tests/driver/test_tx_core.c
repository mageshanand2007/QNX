#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "../../driver/can_types.h"
#include "../../driver/sja1000_hal.h"
#include "../../driver/can_tx_core.h"
#include "mock_sja1000.h"

#define TEST_CORE_POOL_SIZE 4096
static uint8_t g_core_pool_mem[TEST_CORE_POOL_SIZE];

/* Callback tracking structures */
typedef struct callback_event {
    uint32_t       can_id;
    can_tx_event_t event;
} callback_event_t;

#define MAX_RECORDED_EVENTS 32
static callback_event_t g_recorded_events[MAX_RECORDED_EVENTS];
static size_t g_event_count = 0;

static void on_tx_event(const can_frame_t *frame, can_tx_event_t event, void *user_data)
{
    (void)user_data;
    if (g_event_count < MAX_RECORDED_EVENTS && frame != NULL) {
        g_recorded_events[g_event_count].can_id = frame->can_id;
        g_recorded_events[g_event_count].event = event;
        g_event_count++;
    }
}

static void reset_events(void)
{
    memset(g_recorded_events, 0, sizeof(g_recorded_events));
    g_event_count = 0;
}

/* ========================================================================= */
/* Test: FIFO Policy                                                         */
/* ========================================================================= */
static void test_tx_policy_fifo(void)
{
    printf("[TEST] TX Core FIFO policy dispatch...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_FIFO,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f1 = { .can_id = 0x500, .can_dlc = 1, .data = {1}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f2 = { .can_id = 0x100, .can_dlc = 1, .data = {2}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f3 = { .can_id = 0x200, .can_dlc = 1, .data = {3}, .flags = 0, .timestamp_us = 0 };

    /* Enqueue f1 (0x500): Hardware was idle, so f1 loads immediately */
    assert(can_tx_enqueue(&core, &f1) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x500);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* Enqueue f2 (0x100) and f3 (0x200): Enqueued in FIFO order */
    assert(can_tx_enqueue(&core, &f2) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f3) == CAN_STATUS_OK);

    /* No abort should be issued in FIFO policy */
    assert(mock.at_count == 0);

    /* Complete transmission of f1 */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 1);
    assert(g_recorded_events[0].can_id == 0x500 && g_recorded_events[0].event == CAN_TX_EVENT_COMPLETE);

    /* Next frame loaded must be f2 (0x100) by FIFO order */
    assert(mock.last_tx_frame.can_id == 0x100);

    /* Complete f2 */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 2);
    assert(g_recorded_events[1].can_id == 0x100 && g_recorded_events[1].event == CAN_TX_EVENT_COMPLETE);

    /* Next frame loaded must be f3 (0x200) */
    assert(mock.last_tx_frame.can_id == 0x200);

    /* Complete f3 */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 3);
    assert(g_recorded_events[2].can_id == 0x200 && g_recorded_events[2].event == CAN_TX_EVENT_COMPLETE);

    /* Core returns to idle */
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Priority Policy without Abort                                       */
/* ========================================================================= */
static void test_tx_policy_prio_no_abort(void)
{
    printf("[TEST] TX Core PRIO policy (no abort)...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low   = { .can_id = 0x600, .can_dlc = 1, .data = {1}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high  = { .can_id = 0x050, .can_dlc = 1, .data = {2}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_mid   = { .can_id = 0x300, .can_dlc = 1, .data = {3}, .flags = 0, .timestamp_us = 0 };

    /* Enqueue f_low: loads to hardware buffer */
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x600);

    /* Enqueue f_mid then f_high */
    assert(can_tx_enqueue(&core, &f_mid) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);

    /* In CAN_TX_POLICY_PRIO, NO abort command is issued */
    assert(mock.at_count == 0);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* Complete f_low */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 1);
    assert(g_recorded_events[0].can_id == 0x600);

    /* Next frame must be f_high (0x050) because priority queue sorted by CAN ID */
    assert(mock.last_tx_frame.can_id == 0x050);

    /* Complete f_high */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 2);
    assert(g_recorded_events[1].can_id == 0x050);

    /* Next frame must be f_mid (0x300) */
    assert(mock.last_tx_frame.can_id == 0x300);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: PRIO + ABORT Policy: Clean Abort                                    */
/* ========================================================================= */
static void test_tx_policy_prio_abort_clean(void)
{
    printf("[TEST] TX Core PRIO+ABORT policy: Clean Abort resolution...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low  = { .can_id = 0x500, .can_dlc = 2, .data = {0xAA, 0x55}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x020, .can_dlc = 1, .data = {0xFF}, .flags = 0, .timestamp_us = 0 };

    /* 1. Low priority frame enqueued, loads into SJA1000 */
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x500);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* 2. Urgent frame arrives with strictly higher priority (0x020 < 0x500) */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);

    /* Verify Abort command CMR.AT was immediately issued */
    assert(mock.at_count == 1);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* 3. Simulate Clean Abort: SJA1000 canceled transmission (TBS=1, TCS=0) */
    mock_sja1000_trigger_abort_clean(&mock);
    can_tx_irq_handler(&core);

    /* Abort event callback must be received for f_low */
    assert(g_event_count == 1);
    assert(g_recorded_events[0].can_id == 0x500);
    assert(g_recorded_events[0].event == CAN_TX_EVENT_ABORTED);

    /* Urgent frame (0x020) must now be loaded into hardware buffer */
    assert(mock.last_tx_frame.can_id == 0x020);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* 4. Complete urgent frame */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 2);
    assert(g_recorded_events[1].can_id == 0x020);
    assert(g_recorded_events[1].event == CAN_TX_EVENT_COMPLETE);

    /* 5. The aborted low-priority frame (0x500) was preserved in queue, now loaded */
    assert(mock.last_tx_frame.can_id == 0x500);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* Complete low-priority frame */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 3);
    assert(g_recorded_events[2].can_id == 0x500);
    assert(g_recorded_events[2].event == CAN_TX_EVENT_COMPLETE);

    assert(core.state == CAN_TX_STATE_IDLE);

    /* Verify telemetry */
    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.abort_requests_issued == 1);
    assert(stats.aborts_successful == 1);
    assert(stats.aborts_too_late == 0);
    assert(stats.frames_transmitted == 2);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: PRIO + ABORT Policy: Late Abort (Transmission Won Bus)              */
/* ========================================================================= */
static void test_tx_policy_prio_abort_too_late(void)
{
    printf("[TEST] TX Core PRIO+ABORT policy: Late Abort resolution...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low  = { .can_id = 0x400, .can_dlc = 1, .data = {1}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x010, .can_dlc = 1, .data = {2}, .flags = 0, .timestamp_us = 0 };

    /* 1. Low priority frame enqueued, loads into SJA1000 */
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x400);

    /* 2. Urgent frame arrives; abort issued */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(mock.at_count == 1);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* 3. Simulate Late Abort: SJA1000 won arbitration and finished (TBS=1, TCS=1) */
    mock_sja1000_trigger_abort_too_late(&mock);
    can_tx_irq_handler(&core);

    /* f_low was completed on the bus, NOT aborted */
    assert(g_event_count == 1);
    assert(g_recorded_events[0].can_id == 0x400);
    assert(g_recorded_events[0].event == CAN_TX_EVENT_COMPLETE);

    /* Urgent frame (0x010) is loaded into hardware buffer */
    assert(mock.last_tx_frame.can_id == 0x010);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* 4. Complete urgent frame */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(g_event_count == 2);
    assert(g_recorded_events[1].can_id == 0x010);
    assert(g_recorded_events[1].event == CAN_TX_EVENT_COMPLETE);

    /* Core idle; f_low was NOT re-transmitted (no duplicates) */
    assert(core.state == CAN_TX_STATE_IDLE);

    /* Verify telemetry */
    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.abort_requests_issued == 1);
    assert(stats.aborts_successful == 0);
    assert(stats.aborts_too_late == 1);
    assert(stats.frames_transmitted == 2);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Standard & Extended Frame Encoding                                  */
/* ========================================================================= */
static void test_frame_encoding(void)
{
    printf("[TEST] SJA1000 standard and extended frame buffer encoding...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_FIFO,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);

    /* Standard frame */
    can_frame_t std_frame = {
        .can_id = 0x72A,
        .can_dlc = 4,
        .data = { 0x11, 0x22, 0x33, 0x44 },
        .flags = 0,
        .timestamp_us = 100
    };
    assert(can_tx_enqueue(&core, &std_frame) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x72A);
    assert(mock.last_tx_frame.can_dlc == 4);
    assert(mock.last_tx_frame.data[0] == 0x11);
    assert(mock.last_tx_frame.data[3] == 0x44);
    assert((mock.last_tx_frame.flags & CAN_FLAG_EXTENDED) == 0);

    /* Complete standard frame */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    /* Extended frame */
    can_frame_t ext_frame = {
        .can_id = 0x18DAF110,
        .can_dlc = 8,
        .data = { 1, 2, 3, 4, 5, 6, 7, 8 },
        .flags = CAN_FLAG_EXTENDED,
        .timestamp_us = 200
    };
    assert(can_tx_enqueue(&core, &ext_frame) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x18DAF110);
    assert(mock.last_tx_frame.can_dlc == 8);
    assert(mock.last_tx_frame.data[7] == 8);
    assert((mock.last_tx_frame.flags & CAN_FLAG_EXTENDED) != 0);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Same-ID Arrival Order Preserved After Clean Abort                   */
/* ========================================================================= */
static void test_tx_policy_prio_abort_same_id_order(void)
{
    printf("[TEST] TX Core PRIO+ABORT same-ID arrival order after clean abort...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_same1 = { .can_id = 0x200, .can_dlc = 1, .data = {0x11}, .flags = 0, .timestamp_us = 10 };
    can_frame_t f_same2 = { .can_id = 0x200, .can_dlc = 1, .data = {0x22}, .flags = 0, .timestamp_us = 20 };
    can_frame_t f_high  = { .can_id = 0x050, .can_dlc = 1, .data = {0x99}, .flags = 0, .timestamp_us = 30 };

    /* 1. f_same1 loads directly into idle hardware */
    assert(can_tx_enqueue(&core, &f_same1) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x200 && mock.last_tx_frame.data[0] == 0x11);

    /* 2. f_same2 waits in software queue with same CAN ID */
    assert(can_tx_enqueue(&core, &f_same2) == CAN_STATUS_OK);
    assert(mock.at_count == 0);

    /* 3. Urgent f_high triggers abort on f_same1 */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(mock.at_count == 1);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* 4. Clean abort preserves f_same1 ahead of f_same2 while loading f_high */
    mock_sja1000_trigger_abort_clean(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x050);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x200 && mock.last_tx_frame.data[0] == 0x11);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x200 && mock.last_tx_frame.data[0] == 0x22);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

int main(void)
{
    printf("=== Starting CAN TX Core Unit Tests ===\n");
    test_tx_policy_fifo();
    test_tx_policy_prio_no_abort();
    test_tx_policy_prio_abort_clean();
    test_tx_policy_prio_abort_too_late();
    test_frame_encoding();
    test_tx_policy_prio_abort_same_id_order();
    printf("=== All CAN TX Core Unit Tests PASSED ===\n");
    return 0;
}
