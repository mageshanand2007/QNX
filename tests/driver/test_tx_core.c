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

/* ========================================================================= */
/* Test: Watchdog Below and At Threshold                                     */
/* ========================================================================= */
static void test_watchdog_below_and_at_threshold(void)
{
    printf("[TEST] TX Core watchdog below and at 10000 us threshold...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    /* NULL guard and no-op in IDLE */
    assert(can_tx_watchdog_check(NULL, 10000u) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_watchdog_check(&core, 10000u) == CAN_STATUS_OK);
    assert(mock.reset_count == 0);

    can_frame_t f_low  = { .can_id = 0x500, .can_dlc = 1, .data = {0x11}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x020, .can_dlc = 1, .data = {0x22}, .flags = 0, .timestamp_us = 0 };

    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    /* No-op in TRANSMITTING even above threshold */
    assert(can_tx_watchdog_check(&core, 15000u) == CAN_STATUS_OK);
    assert(mock.reset_count == 0);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* Trigger ABORT_PENDING */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* Below threshold (0 us and 9999 us): must not reset */
    assert(can_tx_watchdog_check(&core, 0u) == CAN_STATUS_OK);
    assert(can_tx_watchdog_check(&core, 9999u) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.reset_count == 0);
    assert(g_event_count == 0);

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 0);

    /* Exactly at threshold (10000 us): must trigger soft reset */
    assert(can_tx_watchdog_check(&core, 10000u) == CAN_STATUS_OK);
    assert(mock.reset_count == 1);
    assert((mock.regs[SJA1000_REG_MOD] & SJA1000_MOD_RM) == 0);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);
    assert(mock.last_tx_frame.can_id == 0x020);
    assert(g_event_count == 1);
    assert(g_recorded_events[0].can_id == 0x500 && g_recorded_events[0].event == CAN_TX_EVENT_ABORTED);

    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 1);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Watchdog Recovery Preserves Sequence Order & Prevents Loss/Dupes    */
/* ========================================================================= */
static void test_watchdog_recovery_and_sequence_preservation(void)
{
    printf("[TEST] TX Core watchdog recovery preserves frame and sequence order...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    /* Pre-pollute core struct to verify can_tx_core_init zeroes watchdog_resets */
    memset(&core, 0xA5, sizeof(core));
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 0);

    can_frame_t f_same1 = { .can_id = 0x300, .can_dlc = 1, .data = {0x11}, .flags = 0, .timestamp_us = 10 };
    can_frame_t f_same2 = { .can_id = 0x300, .can_dlc = 1, .data = {0x22}, .flags = 0, .timestamp_us = 20 };
    can_frame_t f_high  = { .can_id = 0x050, .can_dlc = 1, .data = {0x99}, .flags = 0, .timestamp_us = 30 };

    assert(can_tx_enqueue(&core, &f_same1) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_same2) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* Hung hardware: no IRQ arrives; watchdog recovers at 12000 us */
    assert(can_tx_watchdog_check(&core, 12000u) == CAN_STATUS_OK);
    assert(mock.reset_count == 1);
    assert(mock.last_tx_frame.can_id == 0x050);

    /* Complete 0x050 */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);

    /* Interrupted f_same1 (0x11) must precede queued f_same2 (0x22) */
    assert(mock.last_tx_frame.can_id == 0x300 && mock.last_tx_frame.data[0] == 0x11);
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);

    assert(mock.last_tx_frame.can_id == 0x300 && mock.last_tx_frame.data[0] == 0x22);
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);

    assert(core.state == CAN_TX_STATE_IDLE);
    assert(frame_pool_is_empty(&core.pool) == true);
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 1);
    assert(stats.frames_transmitted == 3);
    assert(stats.frames_enqueued == 3);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: PRIO + ABORT Policy: Case C (Arbitration Loss During Abort)         */
/* ========================================================================= */
static void test_tx_policy_prio_abort_case_c_arb_loss(void)
{
    printf("[TEST] TX Core PRIO+ABORT policy: Case C (Arbitration Loss During Abort)...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low  = { .can_id = 0x400, .can_dlc = 1, .data = {0xAA}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x010, .can_dlc = 1, .data = {0xBB}, .flags = 0, .timestamp_us = 0 };

    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.at_count == 1);

    /* Simulate arbitration loss while CMR.AT is active (ALC bit 12) */
    mock_sja1000_trigger_abort_arb_loss(&mock, 12u);
    can_tx_irq_handler(&core);

    assert(g_event_count == 1);
    assert(g_recorded_events[0].can_id == 0x400 && g_recorded_events[0].event == CAN_TX_EVENT_ABORTED);
    assert(mock.last_tx_frame.can_id == 0x010);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x400);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.arbitration_losses == 1);
    assert(stats.aborts_successful == 1);
    assert(stats.aborts_too_late == 0);
    assert(stats.frames_transmitted == 2);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Enqueue Higher & Lower Priority Frames While ABORT_PENDING          */
/* ========================================================================= */
static void test_enqueue_while_abort_pending(void)
{
    printf("[TEST] TX Core enqueue while already in ABORT_PENDING...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low    = { .can_id = 0x500, .can_dlc = 1, .data = {1}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_mid    = { .can_id = 0x100, .can_dlc = 1, .data = {2}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_urgent = { .can_id = 0x020, .can_dlc = 1, .data = {3}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_later  = { .can_id = 0x200, .can_dlc = 1, .data = {4}, .flags = 0, .timestamp_us = 0 };

    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_mid) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.at_count == 1);

    /* Additional arrivals while abort is pending must not re-issue CMR.AT */
    assert(can_tx_enqueue(&core, &f_urgent) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_later) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.at_count == 1);

    /* Clean abort: highest priority (0x020) must be dispatched first */
    mock_sja1000_trigger_abort_clean(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x020);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x100);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x200);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x500);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Pool Exhaustion and Exact 64-Slot Sizing                            */
/* ========================================================================= */
static void test_pool_exhaustion(void)
{
    printf("[TEST] TX Core pool exhaustion and 64-slot capacity sizing...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    /* Verify exact 64-slot buffer formula used by QNX shim and exhaust all 64 slots */
    static uint8_t full_pool_mem[(CAN_TX_CORE_MAX_FRAMES * sizeof(frame_slot_t)) + sizeof(uint64_t)];
    can_tx_core_t full_core;
    assert(can_tx_core_init(&full_core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            full_pool_mem, sizeof(full_pool_mem)) == CAN_STATUS_OK);
    assert(frame_pool_get_capacity(&full_core.pool) == CAN_TX_CORE_MAX_FRAMES);

    can_frame_t frame64 = { .can_id = 0x100, .can_dlc = 1, .data = {0}, .flags = 0, .timestamp_us = 0 };
    for (uint32_t i = 0; i < CAN_TX_CORE_MAX_FRAMES; i++) {
        frame64.can_id = 0x100u + i;
        assert(can_tx_enqueue(&full_core, &frame64) == CAN_STATUS_OK);
        assert(frame_pool_get_free_count(&full_core.pool) == (CAN_TX_CORE_MAX_FRAMES - 1u - i));
    }
    assert(frame_pool_is_full(&full_core.pool) == true);

    /* 65th frame (even urgent 0x001) must be rejected cleanly without issuing CMR.AT */
    frame64.can_id = 0x001u;
    assert(can_tx_enqueue(&full_core, &frame64) == CAN_STATUS_ERR_FULL);
    assert(mock.at_count == 0u);
    assert(full_core.state == CAN_TX_STATE_TRANSMITTING);

    can_tx_stats_t full_stats;
    assert(can_tx_get_stats(&full_core, &full_stats) == CAN_STATUS_OK);
    assert(full_stats.pool_exhaustion_count == 1u);

    /* Completing 1 frame frees a slot for the 65th frame */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&full_core);
    assert(can_tx_enqueue(&full_core, &frame64) == CAN_STATUS_OK);

    while (full_core.state != CAN_TX_STATE_IDLE) {
        mock_sja1000_trigger_tx_complete(&mock);
        can_tx_irq_handler(&full_core);
    }
    assert(frame_pool_is_empty(&full_core.pool) == true);
    assert(can_tx_get_stats(&full_core, &full_stats) == CAN_STATUS_OK);
    assert(full_stats.frames_transmitted == (CAN_TX_CORE_MAX_FRAMES + 1u));

    /* Exhaust a bounded 4-slot pool */
    static uint8_t small_pool_mem[(4u * sizeof(frame_slot_t)) + sizeof(uint64_t)];
    mock_sja1000_init(&mock);
    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO,
                            small_pool_mem, sizeof(small_pool_mem)) == CAN_STATUS_OK);
    assert(frame_pool_get_capacity(&core.pool) == 4u);

    can_frame_t frame = { .can_id = 0x100, .can_dlc = 1, .data = {0}, .flags = 0, .timestamp_us = 0 };
    for (uint32_t i = 0; i < 4u; i++) {
        frame.can_id = 0x100u + i;
        assert(can_tx_enqueue(&core, &frame) == CAN_STATUS_OK);
    }

    frame.can_id = 0x200u;
    assert(can_tx_enqueue(&core, &frame) == CAN_STATUS_ERR_FULL);

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.pool_exhaustion_count == 1u);

    /* Free one slot by completing hardware TX, then enqueue succeeds */
    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(can_tx_enqueue(&core, &frame) == CAN_STATUS_OK);

    while (core.state != CAN_TX_STATE_IDLE) {
        mock_sja1000_trigger_tx_complete(&mock);
        can_tx_irq_handler(&core);
    }
    assert(frame_pool_is_empty(&core.pool) == true);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: IRQ-vs-Watchdog Race (Frame Completed or Aborted Just Before 10 ms) */
/* ========================================================================= */
static void test_watchdog_irq_race_prevents_duplicate_tx(void)
{
    printf("[TEST] TX Core IRQ-vs-watchdog race prevents duplicate transmission...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low  = { .can_id = 0x400, .can_dlc = 1, .data = {0x11}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x010, .can_dlc = 1, .data = {0x22}, .flags = 0, .timestamp_us = 0 };

    /* 1. Late Abort race: f_low finishes on wire right before watchdog fires */
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.tr_count == 1u);

    mock_sja1000_trigger_tx_complete(&mock);
    /* Watchdog wins the mutex before can_tx_irq_handler() runs */
    assert(can_tx_watchdog_check(&core, 10000u) == CAN_STATUS_OK);

    /* Must NOT reset hardware, must NOT increment watchdog_resets, must NOT duplicate f_low */
    assert(mock.reset_count == 0u);
    assert(g_event_count == 1u);
    assert(g_recorded_events[0].can_id == 0x400u && g_recorded_events[0].event == CAN_TX_EVENT_COMPLETE);
    assert(mock.last_tx_frame.can_id == 0x010u);
    assert(mock.tr_count == 2u);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);

    /* Delayed IRQ handler arrival while 0x010 is in TXB (TBS=0) must be a no-op */
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x010u);
    assert(mock.tr_count == 2u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);
    assert(frame_pool_is_empty(&core.pool) == true);

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 0u);
    assert(stats.aborts_too_late == 1u);
    assert(stats.aborts_successful == 0u);
    assert(stats.frames_transmitted == 2u);
    assert(mock.tr_count == 2u);

    /* 2. Clean Abort race: hardware already released (TBS=1, TCS=0) before watchdog fires */
    mock_sja1000_init(&mock);
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    mock_sja1000_trigger_abort_clean(&mock);

    assert(can_tx_watchdog_check(&core, 10000u) == CAN_STATUS_OK);
    assert(mock.reset_count == 0u);
    assert(g_event_count == 1u);
    assert(g_recorded_events[0].can_id == 0x400u && g_recorded_events[0].event == CAN_TX_EVENT_ABORTED);
    assert(mock.last_tx_frame.can_id == 0x010u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x400u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 0u);
    assert(stats.aborts_successful == 1u);
    assert(stats.frames_transmitted == 2u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Watchdog Reset Failure When SR.TBS Remains Zero                     */
/* ========================================================================= */
static void test_watchdog_hw_reset_failure_tbs_stuck_zero(void)
{
    printf("[TEST] TX Core watchdog reset failure when SR.TBS stays 0...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(&core, on_tx_event, NULL);
    reset_events();

    can_frame_t f_low  = { .can_id = 0x500, .can_dlc = 1, .data = {0x11}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x020, .can_dlc = 1, .data = {0x22}, .flags = 0, .timestamp_us = 0 };

    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* Simulate broken hardware that fails to set SR.TBS=1 on MOD.RM=1 */
    mock.stuck_tbs = true;
    assert(can_tx_watchdog_check(&core, 10000u) == CAN_STATUS_ERR_HW);

    assert(mock.reset_count == 1u);
    assert(core.state == CAN_TX_STATE_IDLE);
    assert(core.hw_frame == NULL);
    assert(can_prio_get_count(&core.prio_queue) == 2u);
    assert(frame_pool_get_free_count(&core.pool) == (frame_pool_get_capacity(&core.pool) - 2u));
    assert(g_event_count == 1u);
    assert(g_recorded_events[0].can_id == 0x500u && g_recorded_events[0].event == CAN_TX_EVENT_ABORTED);

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 1u);
    assert(stats.frames_transmitted == 0u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Standard & Extended RTR Frame Encoding                              */
/* ========================================================================= */
static void test_rtr_frame_encoding(void)
{
    printf("[TEST] SJA1000 standard and extended RTR frame encoding...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_FIFO,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);

    can_frame_t std_rtr = {
        .can_id = 0x123,
        .can_dlc = 0,
        .data = { 0 },
        .flags = CAN_FLAG_RTR,
        .timestamp_us = 10
    };
    assert(can_tx_enqueue(&core, &std_rtr) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x123);
    assert(mock.last_tx_frame.can_dlc == 0);
    assert((mock.last_tx_frame.flags & CAN_FLAG_RTR) != 0);
    assert((mock.last_tx_frame.flags & CAN_FLAG_EXTENDED) == 0);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);

    can_frame_t ext_rtr = {
        .can_id = 0x1ABCDE12,
        .can_dlc = 4,
        .data = { 0 },
        .flags = CAN_FLAG_EXTENDED | CAN_FLAG_RTR,
        .timestamp_us = 20
    };
    assert(can_tx_enqueue(&core, &ext_rtr) == CAN_STATUS_OK);
    assert(mock.last_tx_frame.can_id == 0x1ABCDE12);
    assert(mock.last_tx_frame.can_dlc == 4);
    assert((mock.last_tx_frame.flags & CAN_FLAG_RTR) != 0);
    assert((mock.last_tx_frame.flags & CAN_FLAG_EXTENDED) != 0);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Init, API Null Guards, and Pool Alignment/Clamping Boundary Cases   */
/* ========================================================================= */
static void test_tx_core_init_and_api_boundary_guards(void)
{
    printf("[TEST] TX Core init/API boundary guards and pool alignment...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);
    const sja1000_hal_t *hal = mock_sja1000_get_hal(&mock);

    can_tx_core_t core;
    can_frame_t frame = { .can_id = 0x100, .can_dlc = 1, .data = {1}, .flags = 0, .timestamp_us = 0 };
    can_tx_stats_t stats;

    /* Invalid init arguments */
    assert(can_tx_core_init(NULL, hal, CAN_TX_POLICY_FIFO, g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_core_init(&core, NULL, CAN_TX_POLICY_FIFO, g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_ERR_INVALID);

    sja1000_hal_t bad_hal_r = { .user_ctx = &mock, .read_reg = NULL, .write_reg = hal->write_reg };
    sja1000_hal_t bad_hal_w = { .user_ctx = &mock, .read_reg = hal->read_reg, .write_reg = NULL };
    assert(can_tx_core_init(&core, &bad_hal_r, CAN_TX_POLICY_FIFO, g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_core_init(&core, &bad_hal_w, CAN_TX_POLICY_FIFO, g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_ERR_INVALID);

    assert(can_tx_core_init(&core, hal, CAN_TX_POLICY_FIFO, NULL, sizeof(g_core_pool_mem)) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_core_init(&core, hal, CAN_TX_POLICY_FIFO, g_core_pool_mem, 0u) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_core_init(&core, hal, CAN_TX_POLICY_FIFO, g_core_pool_mem, sizeof(frame_slot_t) - 1u) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_core_init(&core, hal, (can_tx_policy_t)99, g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_ERR_INVALID);

    /* Null API guards */
    assert(can_tx_enqueue(NULL, &frame) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_enqueue(&core, NULL) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_get_stats(NULL, &stats) == CAN_STATUS_ERR_INVALID);
    assert(can_tx_get_stats(&core, NULL) == CAN_STATUS_ERR_INVALID);
    can_tx_irq_handler(NULL);
    can_tx_register_callback(NULL, on_tx_event, NULL);

    /* Unaligned pool_mem (+1..+7 byte offsets) with QNX formula must still yield 64 slots */
    static uint8_t unaligned_64[(CAN_TX_CORE_MAX_FRAMES * sizeof(frame_slot_t)) + sizeof(uint64_t) + 8u];
    for (size_t off = 0; off < 8u; off++) {
        assert(can_tx_core_init(&core, hal, CAN_TX_POLICY_PRIO_ABORT,
                                unaligned_64 + off,
                                (CAN_TX_CORE_MAX_FRAMES * sizeof(frame_slot_t)) + sizeof(uint64_t)) == CAN_STATUS_OK);
        assert(frame_pool_get_capacity(&core.pool) == CAN_TX_CORE_MAX_FRAMES);
    }

    /* Unaligned exact 4*sizeof(frame_slot_t) buffer gracefully shrinks to 3 aligned slots */
    static uint8_t unaligned_4[(4u * sizeof(frame_slot_t)) + 4u];
    uint8_t *p3 = unaligned_4 + 3u;
    if (((uintptr_t)p3 & (sizeof(uint64_t) - 1u)) == 0u) {
        p3 += 1u;
    }
    assert(can_tx_core_init(&core, hal, CAN_TX_POLICY_FIFO,
                            p3, 4u * sizeof(frame_slot_t)) == CAN_STATUS_OK);
    assert(frame_pool_get_capacity(&core.pool) == 3u);

    /* Oversized pool buffer clamps cleanly to CAN_TX_CORE_MAX_FRAMES (64) */
    static uint8_t oversized[8192];
    assert(can_tx_core_init(&core, hal, CAN_TX_POLICY_FIFO, oversized, sizeof(oversized)) == CAN_STATUS_OK);
    assert(frame_pool_get_capacity(&core.pool) == CAN_TX_CORE_MAX_FRAMES);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Extended Case C (Same-ID Tie-Break + Non-Aborted ALI Auto-Retry)    */
/* ========================================================================= */
static void test_tx_policy_prio_abort_case_c_extended(void)
{
    printf("[TEST] TX Core Case C extended (same-ID order + non-aborted ALI)...\n");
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

    assert(can_tx_enqueue(&core, &f_same1) == CAN_STATUS_OK);

    /* Non-aborted arbitration loss (IR.ALI=1, SR.TBS=0): auto-retransmit continues */
    mock.regs[SJA1000_REG_IR] |= SJA1000_IR_ALI;
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);
    assert(g_event_count == 0u);

    assert(can_tx_enqueue(&core, &f_same2) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* Case C: arbitration loss while CMR.AT is active preserves f_same1 ahead of f_same2 */
    mock_sja1000_trigger_abort_arb_loss(&mock, 5u);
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

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.arbitration_losses == 2u);
    assert(stats.aborts_successful == 1u);
    assert(stats.frames_transmitted == 3u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Watchdog Edge Cases (MOD Preservation, Non-Release IRQ, Repeat)     */
/* ========================================================================= */
static void test_watchdog_edge_cases(void)
{
    printf("[TEST] TX Core watchdog edge cases (MOD preservation, non-release IRQ, repeat)...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    /* Set non-RM mode bits (STM | AFM) prior to reset */
    mock.regs[SJA1000_REG_MOD] = (uint8_t)(SJA1000_MOD_STM | SJA1000_MOD_AFM);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);

    /* Explicitly verify NULL callback is safe during watchdog & IRQ paths */
    can_tx_register_callback(&core, NULL, NULL);

    can_frame_t f_low  = { .can_id = 0x500, .can_dlc = 1, .data = {1}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_mid  = { .can_id = 0x200, .can_dlc = 1, .data = {2}, .flags = 0, .timestamp_us = 0 };
    can_frame_t f_high = { .can_id = 0x010, .can_dlc = 1, .data = {3}, .flags = 0, .timestamp_us = 0 };

    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_mid) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* Non-release IRQ (IR.RI with SR.TBS=0) while ABORT_PENDING before 10 ms */
    mock.regs[SJA1000_REG_IR] |= SJA1000_IR_RI;
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(can_tx_watchdog_check(&core, 9999u) == CAN_STATUS_OK);
    assert(mock.reset_count == 0u);

    /* Watchdog #1 at 10000 us preserves STM | AFM bits and clears RM */
    assert(can_tx_watchdog_check(&core, 10000u) == CAN_STATUS_OK);
    assert(mock.reset_count == 1u);
    assert(mock.regs[SJA1000_REG_MOD] == (uint8_t)(SJA1000_MOD_STM | SJA1000_MOD_AFM));
    assert(mock.last_tx_frame.can_id == 0x200);

    /* Watchdog #2 when f_high arrives and stalls again */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(can_tx_watchdog_check(&core, UINT64_MAX) == CAN_STATUS_OK);
    assert(mock.reset_count == 2u);
    assert(mock.last_tx_frame.can_id == 0x010);

    while (core.state != CAN_TX_STATE_IDLE) {
        mock_sja1000_trigger_tx_complete(&mock);
        can_tx_irq_handler(&core);
    }
    assert(frame_pool_is_empty(&core.pool) == true);

    can_tx_stats_t stats;
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.watchdog_resets == 2u);
    assert(stats.frames_transmitted == 3u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: PRIO+ABORT Mixed Standard/Extended/RTR & Equal-Priority FIFO Order  */
/* ========================================================================= */
static void test_tx_policy_prio_abort_mixed_frames(void)
{
    printf("[TEST] TX Core PRIO+ABORT mixed-frame arbitration preemption...\n");
    mock_sja1000_t mock;
    mock_sja1000_init(&mock);

    can_tx_core_t core;
    assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), CAN_TX_POLICY_PRIO_ABORT,
                            g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);

    /* 1. Standard Data 0x200 preempted by Extended Data 0x00040000 (base ID 0x001 < 0x200) */
    can_frame_t std_200     = { .can_id = 0x200u,      .can_dlc = 1, .data = {0x10}, .flags = 0 };
    can_frame_t ext_base001 = { .can_id = 0x00040000u, .can_dlc = 1, .data = {0x20}, .flags = CAN_FLAG_EXTENDED };

    assert(can_tx_enqueue(&core, &std_200) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &ext_base001) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.at_count == 1u);

    mock_sja1000_trigger_abort_clean(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x00040000u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x200u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    /* 2. Standard RTR 0x100 preempted by Standard Data 0x100 (RTR=0 < RTR=1) */
    can_frame_t std_100_rtr  = { .can_id = 0x100u, .can_dlc = 0, .data = {0},    .flags = CAN_FLAG_RTR };
    can_frame_t std_100_data = { .can_id = 0x100u, .can_dlc = 1, .data = {0x30}, .flags = 0 };

    assert(can_tx_enqueue(&core, &std_100_rtr) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &std_100_data) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.at_count == 2u);

    mock_sja1000_trigger_abort_clean(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x100u);
    assert((mock.last_tx_frame.flags & CAN_FLAG_RTR) == 0u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x100u);
    assert((mock.last_tx_frame.flags & CAN_FLAG_RTR) != 0u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    /* 3. Extended Data 0x04000000 (base ID 0x100) vs equal Ext Data (no abort) & Std Data 0x100 (abort) */
    can_frame_t ext_base100_a = { .can_id = 0x04000000u, .can_dlc = 1, .data = {0xA1}, .flags = CAN_FLAG_EXTENDED };
    can_frame_t ext_base100_b = { .can_id = 0x04000000u, .can_dlc = 1, .data = {0xB2}, .flags = CAN_FLAG_EXTENDED };

    assert(can_tx_enqueue(&core, &ext_base100_a) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &ext_base100_b) == CAN_STATUS_OK);
    /* Equal priority must NOT trigger CMR.AT */
    assert(core.state == CAN_TX_STATE_TRANSMITTING);
    assert(mock.at_count == 2u);

    /* Standard Data 0x100 (same base ID, RTR=0 < SRR=1) must preempt ext_base100_a */
    assert(can_tx_enqueue(&core, &std_100_data) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(mock.at_count == 3u);

    mock_sja1000_trigger_abort_clean(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x100u && (mock.last_tx_frame.flags & CAN_FLAG_EXTENDED) == 0u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x04000000u && mock.last_tx_frame.data[0] == 0xA1u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(mock.last_tx_frame.can_id == 0x04000000u && mock.last_tx_frame.data[0] == 0xB2u);

    mock_sja1000_trigger_tx_complete(&mock);
    can_tx_irq_handler(&core);
    assert(core.state == CAN_TX_STATE_IDLE);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Test: Rapid Concurrent Enqueue Under Mock Interrupt Bursts (AGENTS §5.2)  */
/* ========================================================================= */

#define STRESS_ID_BASE     0x010u
#define STRESS_FRAME_COUNT 90u   /* Deliberately exceeds the 64-slot pool */
#define STRESS_SATURATION  80u   /* Back-to-back submissions with no IRQ service */
#define STRESS_STEPS       600u
#define STRESS_ID_STRIDE   37u

typedef struct stress_record {
    uint32_t idx;               /**< Frame identity index (0..STRESS_FRAME_COUNT-1) */
    bool     is_complete;       /**< true: COMPLETE event, false: ABORTED event */
} stress_record_t;

static uint32_t       g_stress_lcg_state;
static stress_record_t g_stress_events[STRESS_FRAME_COUNT];
static size_t         g_stress_event_count;
static uint32_t       g_stress_aborted_count;
static bool           g_stress_completed[STRESS_FRAME_COUNT];

/**
 * @brief Deterministic 32-bit LCG (Numerical Recipes constants).
 *        Keeps the burst schedule reproducible without libc rand() state.
 */
static uint32_t stress_lcg_next(void)
{
    g_stress_lcg_state = (g_stress_lcg_state * 1664525u) + 1013904223u;
    return g_stress_lcg_state >> 16;
}

/** @brief Map an arrival index to a permuted standard CAN ID (unique per index). */
static uint32_t stress_frame_id(size_t idx)
{
    return STRESS_ID_BASE + (uint32_t)((idx * STRESS_ID_STRIDE) % STRESS_FRAME_COUNT);
}

static void on_stress_event(const can_frame_t *frame, can_tx_event_t event, void *user_data)
{
    (void)user_data;
    assert(frame != NULL);
    assert(frame->can_id >= STRESS_ID_BASE);
    assert((frame->can_id - STRESS_ID_BASE) < STRESS_FRAME_COUNT);

    if (event == CAN_TX_EVENT_COMPLETE) {
        uint32_t idx = frame->can_id - STRESS_ID_BASE;
        /* A frame must never be reported as transmitted twice */
        assert(g_stress_completed[idx] == false);
        g_stress_completed[idx] = true;
        assert(g_stress_event_count < STRESS_FRAME_COUNT);
        g_stress_events[g_stress_event_count].idx = idx;
        g_stress_events[g_stress_event_count].is_complete = true;
        g_stress_event_count++;
    } else if (event == CAN_TX_EVENT_ABORTED) {
        g_stress_aborted_count++;
    } else {
        /* CAN_TX_EVENT_ERROR must not occur in this scenario */
        assert(event == CAN_TX_EVENT_COMPLETE || event == CAN_TX_EVENT_ABORTED);
    }
}

/** @brief Pool accounting: every accepted frame is still owned until it completes. */
static void stress_check_pool_balance(const can_tx_core_t *core, size_t accepted)
{
    size_t capacity = frame_pool_get_capacity(&core->pool);
    assert(accepted >= g_stress_event_count);
    assert((accepted - g_stress_event_count) <= capacity);
    assert(frame_pool_get_free_count(&core->pool) ==
           (capacity - (accepted - g_stress_event_count)));
}

/**
 * @brief Deliver 1..3 back-to-back hardware interrupts whose resolution is
 *        chosen by the LCG (clean abort, late abort, arbitration loss, spurious RX).
 */
static void stress_deliver_irq_burst(can_tx_core_t *core, mock_sja1000_t *mock)
{
    uint32_t burst = 1u + (stress_lcg_next() % 3u);

    for (uint32_t i = 0; i < burst; i++) {
        if (core->state == CAN_TX_STATE_ABORT_PENDING) {
            switch (stress_lcg_next() % 3u) {
            case 0:
                mock_sja1000_trigger_abort_clean(mock);
                break;
            case 1:
                mock_sja1000_trigger_abort_too_late(mock);
                break;
            default:
                mock_sja1000_trigger_abort_arb_loss(mock, (uint8_t)(stress_lcg_next() % 13u));
                break;
            }
        } else if (core->state == CAN_TX_STATE_TRANSMITTING) {
            if ((stress_lcg_next() % 4u) == 0u) {
                /* Spurious receive interrupt while SR.TBS stays 0: must be a no-op */
                mock->regs[SJA1000_REG_IR] |= SJA1000_IR_RI;
            } else {
                mock_sja1000_trigger_tx_complete(mock);
            }
        } else {
            /* Spurious interrupt with an already released buffer in IDLE */
            mock->regs[SJA1000_REG_IR] |= SJA1000_IR_RI;
        }

        can_tx_irq_handler(core);
    }
}

static void test_concurrent_enqueue_under_irq_bursts(void)
{
    printf("[TEST] TX Core rapid concurrent enqueue under mock IRQ bursts...\n");

    static const can_tx_policy_t policies[3] = {
        CAN_TX_POLICY_FIFO, CAN_TX_POLICY_PRIO, CAN_TX_POLICY_PRIO_ABORT
    };

    for (size_t p = 0; p < 3u; p++) {
        can_tx_policy_t policy = policies[p];
        mock_sja1000_t mock;
        can_tx_core_t core;

        mock_sja1000_init(&mock);
        assert(can_tx_core_init(&core, mock_sja1000_get_hal(&mock), policy,
                                g_core_pool_mem, sizeof(g_core_pool_mem)) == CAN_STATUS_OK);
        can_tx_register_callback(&core, on_stress_event, NULL);

        memset(g_stress_completed, 0, sizeof(g_stress_completed));
        memset(g_stress_events, 0, sizeof(g_stress_events));
        g_stress_event_count = 0;
        g_stress_aborted_count = 0;
        g_stress_lcg_state = 0xC0FFEEu + (uint32_t)(p * 7919u);

        size_t     accepted = 0;
        size_t     next_idx = 0;
        uint32_t   full_rejections = 0;
        size_t     capacity = frame_pool_get_capacity(&core.pool);
        can_frame_t frame;

        memset(&frame, 0, sizeof(frame));

        /*
         * Phase A: rapid enqueue burst with no interrupt servicing. The frame
         * pool, not the bus, must become the limiter, and every refused
         * submission must return CAN_STATUS_ERR_FULL without leaking a slot.
         */
        for (uint32_t step = 0; step < STRESS_SATURATION; step++) {
            frame.can_id = stress_frame_id(next_idx);
            frame.can_dlc = (uint8_t)((next_idx % 8u) + 1u);
            frame.data[0] = (uint8_t)(next_idx & 0xFFu);
            frame.flags = 0;
            frame.timestamp_us = (uint64_t)step * 100u;

            can_status_t st = can_tx_enqueue(&core, &frame);
            if (st == CAN_STATUS_OK) {
                accepted++;
                next_idx++;
            } else {
                assert(st == CAN_STATUS_ERR_FULL);
                full_rejections++;
            }

            stress_check_pool_balance(&core, accepted);
        }

        /* The burst must fill every pool slot exactly once, then reject */
        assert(accepted == capacity);
        assert(full_rejections == (STRESS_SATURATION - capacity));
        assert(full_rejections > 0u);
        assert(frame_pool_is_full(&core.pool) == true);

        /* Phase B: interleaved enqueue and interrupt bursts */
        for (uint32_t step = 0; step < STRESS_STEPS; step++) {
            if ((stress_lcg_next() % 10u) < 6u && next_idx < STRESS_FRAME_COUNT) {
                frame.can_id = stress_frame_id(next_idx);
                frame.can_dlc = (uint8_t)((next_idx % 8u) + 1u);
                frame.data[0] = (uint8_t)(next_idx & 0xFFu);
                frame.flags = 0;
                frame.timestamp_us = (uint64_t)step * 100u;

                uint32_t at_before = mock.at_count;
                can_status_t st = can_tx_enqueue(&core, &frame);

                if (st == CAN_STATUS_OK) {
                    accepted++;
                    next_idx++;

                    if (mock.at_count > at_before) {
                        /* Preemption is legal only for a strictly higher-priority frame */
                        assert(policy == CAN_TX_POLICY_PRIO_ABORT);
                        assert(core.state == CAN_TX_STATE_ABORT_PENDING);
                        assert(core.hw_frame != NULL);
                        assert(can_frame_prio_cmp(&frame, core.hw_frame) < 0);
                    }
                } else {
                    assert(st == CAN_STATUS_ERR_FULL);
                    full_rejections++;
                }
            } else {
                stress_deliver_irq_burst(&core, &mock);
            }

            stress_check_pool_balance(&core, accepted);
        }

        /* Phase C: bounded drain - submit the rest and service hardware */
        for (uint32_t guard = 0; guard < 4000u; guard++) {
            bool progressed = false;

            if (next_idx < STRESS_FRAME_COUNT) {
                frame.can_id = stress_frame_id(next_idx);
                frame.can_dlc = (uint8_t)((next_idx % 8u) + 1u);
                frame.data[0] = (uint8_t)(next_idx & 0xFFu);
                frame.flags = 0;

                can_status_t st = can_tx_enqueue(&core, &frame);
                if (st == CAN_STATUS_OK) {
                    accepted++;
                    next_idx++;
                    progressed = true;
                } else {
                    assert(st == CAN_STATUS_ERR_FULL);
                    full_rejections++;
                }
            }

            if (core.state != CAN_TX_STATE_IDLE) {
                if (core.state == CAN_TX_STATE_ABORT_PENDING) {
                    mock_sja1000_trigger_abort_clean(&mock);
                } else {
                    mock_sja1000_trigger_tx_complete(&mock);
                }
                can_tx_irq_handler(&core);
                progressed = true;
            }

            stress_check_pool_balance(&core, accepted);

            if (!progressed) {
                break;
            }
        }

        /* No frame lost, none duplicated, no resource leaked */
        assert(next_idx == STRESS_FRAME_COUNT);
        assert(core.state == CAN_TX_STATE_IDLE);
        assert(core.hw_frame == NULL);
        assert(g_stress_event_count == STRESS_FRAME_COUNT);
        for (size_t i = 0; i < STRESS_FRAME_COUNT; i++) {
            assert(g_stress_completed[i] == true);
        }
        assert(frame_pool_is_empty(&core.pool) == true);
        assert(can_fifo_get_count(&core.fifo_queue) == 0u);
        assert(can_prio_get_count(&core.prio_queue) == 0u);

        can_tx_stats_t stats;
        assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
        assert(stats.frames_enqueued == STRESS_FRAME_COUNT);
        assert(stats.frames_transmitted == STRESS_FRAME_COUNT);
        assert(stats.pool_exhaustion_count == full_rejections);
        assert(stats.watchdog_resets == 0u);
        assert(stats.abort_requests_issued == mock.at_count);
        assert((stats.aborts_successful + stats.aborts_too_late) == mock.at_count);
        assert(g_stress_aborted_count == stats.aborts_successful);

        /* Every hardware load resolves into exactly one COMPLETE or ABORTED event */
        assert(((uint32_t)g_stress_event_count + g_stress_aborted_count) == mock.tr_count);
        /* Each clean abort forces exactly one extra TX buffer load */
        assert(mock.tr_count == (STRESS_FRAME_COUNT + stats.aborts_successful));

        if (policy == CAN_TX_POLICY_FIFO) {
            /* Strict arrival order is preserved even with IRQ bursts and pool pressure */
            assert(mock.at_count == 0u);
            for (size_t i = 0; i < STRESS_FRAME_COUNT; i++) {
                assert(g_stress_events[i].is_complete == true);
                assert(g_stress_events[i].idx == ((i * STRESS_ID_STRIDE) % STRESS_FRAME_COUNT));
            }
        } else if (policy == CAN_TX_POLICY_PRIO) {
            /* PRIO never aborts the hardware buffer */
            assert(mock.at_count == 0u);
            assert(stats.aborts_successful == 0u);
            assert(stats.aborts_too_late == 0u);
        } else {
            /* PRIO_ABORT must exercise both abort resolutions under burst pressure */
            assert(mock.at_count > 0u);
            assert((stats.aborts_successful + stats.aborts_too_late) == mock.at_count);
        }

        printf("  [%s] enqueued=%u full=%u at=%u ok=%u late=%u tr=%u\n",
               (policy == CAN_TX_POLICY_FIFO) ? "FIFO" :
               (policy == CAN_TX_POLICY_PRIO) ? "PRIO" : "PRIO_ABORT",
               (unsigned)stats.frames_enqueued, (unsigned)full_rejections,
               (unsigned)mock.at_count, (unsigned)stats.aborts_successful,
               (unsigned)stats.aborts_too_late, (unsigned)mock.tr_count);
    }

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
    test_watchdog_below_and_at_threshold();
    test_watchdog_recovery_and_sequence_preservation();
    test_tx_policy_prio_abort_case_c_arb_loss();
    test_enqueue_while_abort_pending();
    test_pool_exhaustion();
    test_watchdog_irq_race_prevents_duplicate_tx();
    test_watchdog_hw_reset_failure_tbs_stuck_zero();
    test_rtr_frame_encoding();
    test_tx_core_init_and_api_boundary_guards();
    test_tx_policy_prio_abort_case_c_extended();
    test_watchdog_edge_cases();
    test_tx_policy_prio_abort_mixed_frames();
    test_concurrent_enqueue_under_irq_bursts();
    printf("=== All CAN TX Core Unit Tests PASSED ===\n");
    return 0;
}
