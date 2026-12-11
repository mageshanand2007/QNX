#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "../../driver/can_types.h"
#include "../../driver/sja1000_hal.h"
#include "../../driver/can_tx_core.h"
#include "../../sim/sja1000.h"
#include "../../sim/can_bus.h"
#include "../../sim/trace.h"

#define E2E_POOL_SIZE 4096u
static uint8_t g_e2e_pool_mem[E2E_POOL_SIZE];

typedef struct e2e_event_record {
    uint32_t       can_id;
    uint8_t        first_byte;
    can_tx_event_t event;
} e2e_event_record_t;

#define E2E_MAX_EVENTS 32u

typedef struct e2e_tracker {
    e2e_event_record_t events[E2E_MAX_EVENTS];
    size_t             event_count;
    uint32_t           tx_order[E2E_MAX_EVENTS];
    uint8_t            tx_first_byte[E2E_MAX_EVENTS];
    size_t             tx_count;
} e2e_tracker_t;

static void e2e_callback(const can_frame_t *frame, can_tx_event_t event, void *user_data)
{
    e2e_tracker_t *tracker = (e2e_tracker_t *)user_data;

    if (tracker == NULL || frame == NULL) {
        return;
    }

    if (tracker->event_count < E2E_MAX_EVENTS) {
        tracker->events[tracker->event_count].can_id = frame->can_id;
        tracker->events[tracker->event_count].first_byte = frame->data[0];
        tracker->events[tracker->event_count].event = event;
        tracker->event_count++;
    }
    if (event == CAN_TX_EVENT_COMPLETE && tracker->tx_count < E2E_MAX_EVENTS) {
        tracker->tx_order[tracker->tx_count] = frame->can_id;
        tracker->tx_first_byte[tracker->tx_count] = frame->data[0];
        tracker->tx_count++;
    }
}

static void setup_sim_and_driver(sja1000_dev_t *dev,
                                 sim_trace_t *trace,
                                 sim_bus_t *bus,
                                 can_tx_core_t *core,
                                 can_tx_policy_t policy,
                                 e2e_tracker_t *tracker)
{
    const sja1000_hal_t *hal;

    sja1000_init(dev);
    sim_trace_init(trace);
    sim_bus_init(bus, dev, trace);
    hal = sja1000_get_hal(dev);
    assert(hal != NULL);

    /* Exit Reset Mode and enable TX / Arbitration Lost / Bus Error IRQs */
    hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_IER,
                   SJA1000_IR_TI | SJA1000_IR_ALI | SJA1000_IR_BEI);

    memset(tracker, 0, sizeof(*tracker));
    assert(can_tx_core_init(core, hal, policy, g_e2e_pool_mem, sizeof(g_e2e_pool_mem)) == CAN_STATUS_OK);
    can_tx_register_callback(core, e2e_callback, tracker);
}

static void step_and_service_irq(sim_bus_t *bus,
                                 sja1000_dev_t *dev,
                                 can_tx_core_t *core,
                                 uint64_t dt_ns)
{
    sim_bus_step(bus, dt_ns);
    if (sja1000_irq_asserted(dev)) {
        can_tx_irq_handler(core);
    }
}

static can_frame_t make_frame(uint32_t id, uint8_t dlc, uint8_t b0, uint32_t flags)
{
    can_frame_t f;
    uint8_t i;

    memset(&f, 0, sizeof(f));
    f.can_id = id;
    f.can_dlc = dlc;
    f.flags = flags;
    for (i = 0; i < dlc && i < 8u; i++) {
        f.data[i] = (uint8_t)(b0 + i);
    }
    return f;
}

/* ========================================================================= */
/* E2E Test: FIFO vs PRIO_ABORT Under Bus Contention (Arbitration Loss Race) */
/* ========================================================================= */
static void test_e2e_fifo_vs_prio_abort_preemption(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    can_tx_core_t core;
    e2e_tracker_t tracker;
    can_tx_stats_t stats;

    can_frame_t f_bg   = make_frame(0x050u, 2u, 0xAAu, 0u);
    can_frame_t f_low  = make_frame(0x400u, 2u, 0x10u, 0u);
    can_frame_t f_high = make_frame(0x010u, 2u, 0x90u, 0u);
    uint32_t step;

    printf("[TEST] E2E FIFO vs PRIO_ABORT under virtual bus contention...\n");

    /* 1. FIFO baseline: low-priority 0x400 completes before urgent 0x010 */
    setup_sim_and_driver(&dev, &trace, &bus, &core, CAN_TX_POLICY_FIFO, &tracker);
    assert(sim_bus_inject(&bus, 1u, &f_bg) == true);
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);

    step_and_service_irq(&bus, &dev, &core, 1000u); /* ARBITRATING */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);

    for (step = 0; step < 12u && core.state != CAN_TX_STATE_IDLE; step++) {
        step_and_service_irq(&bus, &dev, &core, 1000u);
    }

    assert(core.state == CAN_TX_STATE_IDLE);
    assert(tracker.tx_count == 2u);
    assert(tracker.tx_order[0] == 0x400u);
    assert(tracker.tx_order[1] == 0x010u);
    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.arbitration_losses == 1u);
    assert(stats.abort_requests_issued == 0u);

    /* 2. PRIO_ABORT: 0x010 preempts 0x400 when 0x400 loses arbitration to 0x050 */
    setup_sim_and_driver(&dev, &trace, &bus, &core, CAN_TX_POLICY_PRIO_ABORT, &tracker);
    assert(sim_bus_inject(&bus, 1u, &f_bg) == true);
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);

    step_and_service_irq(&bus, &dev, &core, 1000u); /* ARBITRATING */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);
    assert(sja1000_abort_pending(&dev) == true);

    /* Step 2: 0x050 wins, 0x400 loses arbitration -> clean abort -> 0x010 loads */
    step_and_service_irq(&bus, &dev, &core, 1000u);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);
    assert(core.hw_frame != NULL);
    assert(core.hw_frame->can_id == 0x010u);

    for (step = 0; step < 12u && core.state != CAN_TX_STATE_IDLE; step++) {
        step_and_service_irq(&bus, &dev, &core, 1000u);
    }

    assert(core.state == CAN_TX_STATE_IDLE);
    assert(tracker.tx_count == 2u);
    assert(tracker.tx_order[0] == 0x010u);
    assert(tracker.tx_order[1] == 0x400u);

    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.abort_requests_issued == 1u);
    assert(stats.aborts_successful == 1u);
    assert(stats.aborts_too_late == 0u);
    assert(stats.arbitration_losses == 1u);
    assert(stats.frames_transmitted == 2u);
    assert(sim_trace_count_type(&trace, SIM_EV_ABORT_RESOLVED_CLEAN) == 1u);
    assert(sim_trace_count_node_type(&trace, SIM_EV_TX_ACK, SIM_SJA1000_NODE_ID) == 2u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* E2E Test: Late Abort Race with Real SJA1000 Simulation                    */
/* ========================================================================= */
static void test_e2e_late_abort_race(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    can_tx_core_t core;
    e2e_tracker_t tracker;
    can_tx_stats_t stats;

    can_frame_t f_low  = make_frame(0x400u, 3u, 0x20u, 0u);
    can_frame_t f_high = make_frame(0x010u, 3u, 0x30u, 0u);
    uint32_t step;

    printf("[TEST] E2E late abort race (frame already won arbitration)...\n");

    setup_sim_and_driver(&dev, &trace, &bus, &core, CAN_TX_POLICY_PRIO_ABORT, &tracker);
    assert(can_tx_enqueue(&core, &f_low) == CAN_STATUS_OK);

    /* Advance past arbitration so 0x400 is ON_BUS */
    step_and_service_irq(&bus, &dev, &core, 1000u); /* ARBITRATING */
    step_and_service_irq(&bus, &dev, &core, 1000u); /* ON_BUS */
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_ON_BUS);

    /* Urgent frame arrives while 0x400 is already transmitting on the wire */
    assert(can_tx_enqueue(&core, &f_high) == CAN_STATUS_OK);
    assert(core.state == CAN_TX_STATE_ABORT_PENDING);

    /* Next bus step completes 0x400 -> late abort -> core loads 0x010 */
    step_and_service_irq(&bus, &dev, &core, 1000u);
    assert(core.state == CAN_TX_STATE_TRANSMITTING);
    assert(core.hw_frame != NULL);
    assert(core.hw_frame->can_id == 0x010u);

    for (step = 0; step < 6u && core.state != CAN_TX_STATE_IDLE; step++) {
        step_and_service_irq(&bus, &dev, &core, 1000u);
    }

    assert(core.state == CAN_TX_STATE_IDLE);
    assert(tracker.tx_count == 2u);
    assert(tracker.tx_order[0] == 0x400u);
    assert(tracker.tx_order[1] == 0x010u);

    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.abort_requests_issued == 1u);
    assert(stats.aborts_successful == 0u);
    assert(stats.aborts_too_late == 1u);
    assert(stats.frames_transmitted == 2u);
    assert(sim_trace_count_type(&trace, SIM_EV_ABORT_RESOLVED_LATE) == 1u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* E2E Test: Priority Ordering, Tie-Breaking & Extended/RTR Frame Formats    */
/* ========================================================================= */
static void test_e2e_priority_tie_and_formats(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    can_tx_core_t core;
    e2e_tracker_t tracker;
    can_tx_stats_t stats;

    can_frame_t f_initial = make_frame(0x500u, 2u, 0x01u, 0u);
    can_frame_t f_tie1    = make_frame(0x200u, 4u, 0xA1u, 0u);
    can_frame_t f_ext     = make_frame(0x100u, 6u, 0x50u, CAN_FLAG_EXTENDED);
    can_frame_t f_tie2    = make_frame(0x200u, 4u, 0xB2u, 0u);
    can_frame_t f_rtr     = make_frame(0x080u, 0u, 0x00u, CAN_FLAG_RTR);
    uint32_t step;

    printf("[TEST] E2E PRIO tie-breaking and Standard/Extended/RTR PeliCAN encoding...\n");

    setup_sim_and_driver(&dev, &trace, &bus, &core, CAN_TX_POLICY_PRIO, &tracker);

    assert(can_tx_enqueue(&core, &f_initial) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_tie1) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_ext) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_tie2) == CAN_STATUS_OK);
    assert(can_tx_enqueue(&core, &f_rtr) == CAN_STATUS_OK);

    for (step = 0; step < 30u && core.state != CAN_TX_STATE_IDLE; step++) {
        sim_bus_step(&bus, 1000u);
        if (sja1000_irq_asserted(&dev)) {
            const sim_can_bus_packet_t *pkt = sim_bus_winner(&bus);
            assert(pkt != NULL);
            if (pkt->frame.can_id == 0x100u) {
                assert((pkt->frame.flags & CAN_FLAG_EXTENDED) != 0);
                assert(pkt->frame.can_dlc == 6u);
                assert(pkt->frame.data[5] == 0x55u);
            } else if (pkt->frame.can_id == 0x080u) {
                assert((pkt->frame.flags & CAN_FLAG_RTR) != 0);
                assert(pkt->frame.can_dlc == 0u);
            }
            can_tx_irq_handler(&core);
        }
    }

    assert(core.state == CAN_TX_STATE_IDLE);
    assert(tracker.tx_count == 5u);
    assert(tracker.tx_order[0] == 0x500u);
    /*
     * The driver's software PRIO queue is keyed on the raw can_id
     * (docs/INTERFACES.md section 6.1), so 0x080 is dequeued before 0x100
     * even though the extended frame's 11-bit base ID (0x000) would outrank
     * it in a simultaneous bus arbitration. The bus-level comparison of
     * mixed formats is exercised separately by
     * test_e2e_mixed_format_arbitration().
     */
    assert(tracker.tx_order[1] == 0x080u);
    assert(tracker.tx_order[2] == 0x100u);
    assert(tracker.tx_order[3] == 0x200u && tracker.tx_first_byte[3] == 0xA1u);
    assert(tracker.tx_order[4] == 0x200u && tracker.tx_first_byte[4] == 0xB2u);

    assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
    assert(stats.frames_enqueued == 5u);
    assert(stats.frames_transmitted == 5u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* E2E Test: Mixed Standard/Extended/RTR Bus Arbitration                     */
/* ========================================================================= */
static void test_e2e_mixed_format_arbitration(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    can_tx_core_t core;
    e2e_tracker_t tracker;
    can_tx_stats_t stats;
    const sja1000_hal_t *hal;
    const sim_can_bus_packet_t *pkt;

    printf("[TEST] E2E mixed-format bus arbitration (base ID and IDE)...\n");

    /*
     * Scenario 1: extended 0x100 has 11-bit base ID 0x000, so it must beat
     * standard RTR 0x080 when both contend in the same arbitration round.
     */
    {
        can_frame_t f_std_rtr = make_frame(0x080u, 0u, 0x00u, CAN_FLAG_RTR);
        can_frame_t f_ext     = make_frame(0x100u, 2u, 0x60u, CAN_FLAG_EXTENDED);

        setup_sim_and_driver(&dev, &trace, &bus, &core, CAN_TX_POLICY_PRIO, &tracker);

        /* Driver owns the standard RTR frame; extended frame is bus traffic. */
        assert(can_tx_enqueue(&core, &f_std_rtr) == CAN_STATUS_OK);
        assert(sim_bus_inject(&bus, 1u, &f_ext) == true);

        step_and_service_irq(&bus, &dev, &core, 1000u); /* PENDING -> ARBITRATING */
        step_and_service_irq(&bus, &dev, &core, 1000u); /* Resolve */

        pkt = sim_bus_winner(&bus);
        assert(pkt != NULL);
        assert(pkt->sender_node_id == 1u);
        assert(pkt->frame.can_id == 0x100u);
        assert((pkt->frame.flags & CAN_FLAG_EXTENDED) != 0);

        /* 0x080 vs base 0x000 first differs at ID bit 3; controller retries. */
        hal = sja1000_get_hal(&dev);
        assert(hal != NULL);
        assert((hal->read_reg(hal->user_ctx, SJA1000_REG_ALC) & 0x1Fu) == 3u);
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_PENDING);
        assert(core.state == CAN_TX_STATE_TRANSMITTING);
        assert(can_tx_get_stats(&core, &stats) == CAN_STATUS_OK);
        assert(stats.arbitration_losses == 1u);
    }

    /*
     * Scenario 2: with the same 11-bit base ID, standard RTR drives IDE
     * dominant and must beat the extended frame, which drives SRR then IDE
     * recessive.
     */
    {
        can_frame_t f_std_rtr = make_frame(0x155u, 0u, 0x00u, CAN_FLAG_RTR);
        can_frame_t f_ext     = make_frame(0x155u << 18, 2u, 0x70u, CAN_FLAG_EXTENDED);

        setup_sim_and_driver(&dev, &trace, &bus, &core, CAN_TX_POLICY_PRIO, &tracker);

        assert(can_tx_enqueue(&core, &f_std_rtr) == CAN_STATUS_OK);
        assert(sim_bus_inject(&bus, 1u, &f_ext) == true);

        step_and_service_irq(&bus, &dev, &core, 1000u); /* PENDING -> ARBITRATING */
        step_and_service_irq(&bus, &dev, &core, 1000u); /* Controller wins on IDE */
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_ON_BUS);

        step_and_service_irq(&bus, &dev, &core, 1000u); /* ON_WIRE -> ACK */
        pkt = sim_bus_winner(&bus);
        assert(pkt != NULL);
        assert(pkt->sender_node_id == SIM_SJA1000_NODE_ID);
        assert(pkt->frame.can_id == 0x155u);
        assert((pkt->frame.flags & CAN_FLAG_RTR) != 0);
        assert((pkt->frame.flags & CAN_FLAG_EXTENDED) == 0);

        assert(core.state == CAN_TX_STATE_IDLE);
        assert(tracker.tx_count == 1u);
        assert(tracker.tx_order[0] == 0x155u);
    }

    printf("  -> PASS\n");
}

int main(void)
{
    printf("=== Starting Sim + Driver End-to-End Integration Tests ===\n");
    test_e2e_fifo_vs_prio_abort_preemption();
    test_e2e_late_abort_race();
    test_e2e_priority_tie_and_formats();
    test_e2e_mixed_format_arbitration();
    printf("=== All Sim + Driver Integration Tests PASSED ===\n");
    return 0;
}
