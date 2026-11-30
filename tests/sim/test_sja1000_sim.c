#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "../../sim/sja1000.h"
#include "../../sim/can_bus.h"
#include "../../sim/trace.h"

static can_frame_t make_std_frame(uint32_t id, uint8_t dlc, uint8_t seed)
{
    can_frame_t f;
    uint8_t i;

    memset(&f, 0, sizeof(f));
    f.can_id = id & 0x7FFu;
    f.can_dlc = dlc;
    f.flags = 0;
    for (i = 0; i < dlc && i < 8u; i++) {
        f.data[i] = (uint8_t)(seed + i);
    }
    return f;
}

static can_frame_t make_ext_frame(uint32_t id, uint8_t dlc, uint8_t seed)
{
    can_frame_t f;
    uint8_t i;

    memset(&f, 0, sizeof(f));
    f.can_id = id & 0x1FFFFFFFu;
    f.can_dlc = dlc;
    f.flags = CAN_FLAG_EXTENDED;
    for (i = 0; i < dlc && i < 8u; i++) {
        f.data[i] = (uint8_t)(seed + i);
    }
    return f;
}

static void load_tx_buffer(const sja1000_hal_t *hal, const can_frame_t *frame)
{
    bool is_eff = (frame->flags & CAN_FLAG_EXTENDED) != 0;
    bool is_rtr = (frame->flags & CAN_FLAG_RTR) != 0;
    uint8_t dlc = (frame->can_dlc > 8u) ? 8u : frame->can_dlc;
    uint8_t info = (uint8_t)(dlc & SJA1000_FRAME_INFO_DLC_MASK);
    uint8_t i;

    if (is_eff) {
        info |= SJA1000_FRAME_INFO_EFF;
    }
    if (is_rtr) {
        info |= SJA1000_FRAME_INFO_RTR;
    }

    hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE, info);
    if (!is_eff) {
        hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE + 1u, (uint8_t)(frame->can_id >> 3));
        hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE + 2u, (uint8_t)((frame->can_id & 0x07u) << 5));
        for (i = 0; i < dlc; i++) {
            hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 3u + i), frame->data[i]);
        }
    } else {
        hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE + 1u, (uint8_t)(frame->can_id >> 21));
        hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE + 2u, (uint8_t)(frame->can_id >> 13));
        hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE + 3u, (uint8_t)(frame->can_id >> 5));
        hal->write_reg(hal->user_ctx, SJA1000_REG_TXB_BASE + 4u, (uint8_t)((frame->can_id & 0x1Fu) << 3));
        for (i = 0; i < dlc; i++) {
            hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 5u + i), frame->data[i]);
        }
    }
}

/* ========================================================================= */
/* Reset Mode, Register Guards & IRQ Read-Clear Semantics                    */
/* ========================================================================= */
static void test_reset_mode_and_registers(void)
{
    sja1000_dev_t dev;
    const sja1000_hal_t *hal;
    can_frame_t frame = make_std_frame(0x123u, 2u, 0xA0u);

    printf("[TEST] SJA1000 PeliCAN reset mode and register guards...\n");

    sja1000_init(&dev);
    hal = sja1000_get_hal(&dev);
    assert(hal != NULL);

    /* Starts in Reset Mode with PeliCAN CDR bit 7 set */
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_MOD) & SJA1000_MOD_RM) != 0);
    assert((hal->read_reg(hal->user_ctx, 0x1Fu) & 0x80u) != 0);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_TBS) != 0);

    /* Timing & EWLR writable in reset mode */
    hal->write_reg(hal->user_ctx, SJA1000_REG_BTR0, 0x03u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_BTR1, 0x1Cu);
    hal->write_reg(hal->user_ctx, SJA1000_REG_EWLR, 48u);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_BTR0) == 0x03u);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_BTR1) == 0x1Cu);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_EWLR) == 48u);

    /* CMR.TR is ignored while in reset mode */
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_IDLE);

    /* Exit reset mode; BTR0/BTR1 become read-only */
    hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_BTR0, 0xFFu);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_BTR0) == 0x03u);

    /* Enable TX interrupt and verify IR clears on read */
    hal->write_reg(hal->user_ctx, SJA1000_REG_IER, SJA1000_IR_TI);
    load_tx_buffer(hal, &frame);
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_PENDING);

    /* Abort while pending triggers IR.TI and asserts IRQ line */
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_AT);
    assert(sja1000_irq_asserted(&dev) == true);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_IR) & SJA1000_IR_TI) != 0);
    assert(sja1000_irq_asserted(&dev) == false);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_IR) == 0u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Multi-Node Bus Arbitration & Auto-Retransmission                          */
/* ========================================================================= */
static void test_arbitration_lowest_id_wins(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    const sja1000_hal_t *hal;
    const sim_can_bus_packet_t *winner;

    can_frame_t ctrl_frame = make_std_frame(0x300u, 3u, 0x10u);
    can_frame_t inj1_frame = make_std_frame(0x100u, 2u, 0x20u);
    can_frame_t inj2_frame = make_std_frame(0x200u, 4u, 0x30u);

    printf("[TEST] Multi-node CAN arbitration (lowest numerical ID wins)...\n");

    sja1000_init(&dev);
    sim_trace_init(&trace);
    sim_bus_init(&bus, &dev, &trace);
    hal = sja1000_get_hal(&dev);

    hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_IER, SJA1000_IR_TI | SJA1000_IR_ALI | SJA1000_IR_RI);

    load_tx_buffer(hal, &ctrl_frame);
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);

    assert(sim_bus_inject(&bus, 1u, &inj1_frame) == true);
    assert(sim_bus_inject(&bus, 2u, &inj2_frame) == true);
    /* Duplicate node_id 0 (controller) is rejected */
    assert(sim_bus_inject(&bus, SIM_SJA1000_NODE_ID, &inj1_frame) == false);

    /* Step 1: IDLE -> ARBITRATING */
    sim_bus_step(&bus, 1000u);
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_ARBITRATING);

    /* Step 2: Arbitration resolves -> 0x100 (node 1) wins, controller loses at bit 1 */
    sim_bus_step(&bus, 1000u);
    winner = sim_bus_winner(&bus);
    assert(winner != NULL);
    assert(winner->sender_node_id == 1u);
    assert(winner->frame.can_id == 0x100u);
    assert(winner->frame.data[0] == 0x20u);

    /* Controller lost arbitration at bit 1 (0x300 vs 0x100: bit 9 differs -> bit index 1) */
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_ALC) & 0x1Fu) == 1u);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_RBS) != 0);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_TBS) == 0);
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_PENDING);

    /* Clear IR and release RX buffer */
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_IR) & (SJA1000_IR_ALI | SJA1000_IR_RI)) ==
           (SJA1000_IR_ALI | SJA1000_IR_RI));
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_RRB);

    /* Next round: controller (0x300) vs remaining injector 2 (0x200) -> 0x200 wins */
    sim_bus_step(&bus, 1000u);
    sim_bus_step(&bus, 1000u);
    winner = sim_bus_winner(&bus);
    assert(winner != NULL);
    assert(winner->sender_node_id == 2u);
    assert(winner->frame.can_id == 0x200u);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_ALC) & 0x1Fu) == 2u);

    /* Leave RX unread and let controller auto-retransmit and win without contending traffic */
    sim_bus_step(&bus, 1000u);
    sim_bus_step(&bus, 1000u);
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_ON_BUS);
    sim_bus_step(&bus, 1000u);

    winner = sim_bus_winner(&bus);
    assert(winner != NULL);
    assert(winner->sender_node_id == SIM_SJA1000_NODE_ID);
    assert(winner->frame.can_id == 0x300u);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & (SJA1000_SR_TBS | SJA1000_SR_TCS)) ==
           (SJA1000_SR_TBS | SJA1000_SR_TCS));
    assert(sim_trace_count_type(&trace, SIM_EV_TX_ACK) == 1u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Abort Race Matrix (AGENTS.md Section 5.1)                                 */
/* ========================================================================= */
static void test_abort_race_matrix(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    const sja1000_hal_t *hal;

    printf("[TEST] Abort Race Matrix (Cases A, B, and C)...\n");

    /* Case A: Abort issued while bus is idle (TCS=0, TBS=1) */
    {
        can_frame_t f = make_std_frame(0x450u, 2u, 0x01u);
        sja1000_init(&dev);
        sim_trace_init(&trace);
        sim_bus_init(&bus, &dev, &trace);
        hal = sja1000_get_hal(&dev);
        hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
        hal->write_reg(hal->user_ctx, SJA1000_REG_IER, SJA1000_IR_TI);

        load_tx_buffer(hal, &f);
        hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
        hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_AT);

        uint8_t sr = hal->read_reg(hal->user_ctx, SJA1000_REG_SR);
        uint8_t ir = hal->read_reg(hal->user_ctx, SJA1000_REG_IR);
        assert((sr & SJA1000_SR_TBS) != 0);
        assert((sr & SJA1000_SR_TCS) == 0);
        assert((ir & SJA1000_IR_TI) != 0);
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_IDLE);
        assert(sim_trace_count_type(&trace, SIM_EV_ABORT_RESOLVED_CLEAN) == 1u);
        assert(sim_trace_count_type(&trace, SIM_EV_TX_ACK) == 0u);
    }

    /* Case B: Abort issued after winning arbitration (late abort: TCS=1, TBS=1) */
    {
        can_frame_t f_ctrl = make_std_frame(0x100u, 4u, 0x11u);
        can_frame_t f_inj  = make_std_frame(0x500u, 4u, 0x22u);

        sja1000_init(&dev);
        sim_trace_init(&trace);
        sim_bus_init(&bus, &dev, &trace);
        hal = sja1000_get_hal(&dev);
        hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
        hal->write_reg(hal->user_ctx, SJA1000_REG_IER, SJA1000_IR_TI);

        load_tx_buffer(hal, &f_ctrl);
        hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
        assert(sim_bus_inject(&bus, 1u, &f_inj) == true);

        sim_bus_step(&bus, 1000u); /* ARBITRATING */
        sim_bus_step(&bus, 1000u); /* Controller wins -> ON_BUS */
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_ON_BUS);

        /* Driver issues abort while frame is already on the wire */
        hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_AT);
        assert(sja1000_abort_pending(&dev) == true);
        assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_TBS) == 0);

        sim_bus_step(&bus, 1000u); /* Frame finishes & ACKs */
        uint8_t sr = hal->read_reg(hal->user_ctx, SJA1000_REG_SR);
        uint8_t ir = hal->read_reg(hal->user_ctx, SJA1000_REG_IR);
        assert((sr & SJA1000_SR_TBS) != 0);
        assert((sr & SJA1000_SR_TCS) != 0);
        assert((ir & SJA1000_IR_TI) != 0);
        assert(sim_bus_winner(&bus) != NULL);
        assert(sim_bus_winner(&bus)->frame.can_id == 0x100u);
        assert(sim_trace_count_type(&trace, SIM_EV_ABORT_RESOLVED_LATE) == 1u);
        assert(sim_trace_count_type(&trace, SIM_EV_TX_ACK) == 1u);
    }

    /* Case C: Abort issued during arbitration and frame loses (TCS=0, TBS=1, ALC captured) */
    {
        can_frame_t f_ctrl = make_std_frame(0x600u, 4u, 0x33u);
        can_frame_t f_inj  = make_std_frame(0x050u, 4u, 0x44u);

        sja1000_init(&dev);
        sim_trace_init(&trace);
        sim_bus_init(&bus, &dev, &trace);
        hal = sja1000_get_hal(&dev);
        hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
        hal->write_reg(hal->user_ctx, SJA1000_REG_IER, SJA1000_IR_TI | SJA1000_IR_ALI);

        load_tx_buffer(hal, &f_ctrl);
        hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
        assert(sim_bus_inject(&bus, 1u, &f_inj) == true);

        sim_bus_step(&bus, 1000u); /* ARBITRATING */
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_ARBITRATING);

        /* Abort issued mid-arbitration */
        hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_AT);
        assert(sja1000_abort_pending(&dev) == true);

        sim_bus_step(&bus, 1000u); /* Controller loses arbitration -> abort suppresses retry */
        uint8_t sr = hal->read_reg(hal->user_ctx, SJA1000_REG_SR);
        uint8_t ir = hal->read_reg(hal->user_ctx, SJA1000_REG_IR);
        uint8_t alc = hal->read_reg(hal->user_ctx, SJA1000_REG_ALC);

        assert((sr & SJA1000_SR_TBS) != 0);
        assert((sr & SJA1000_SR_TCS) == 0);
        assert((ir & SJA1000_IR_TI) != 0);
        assert((ir & SJA1000_IR_ALI) != 0);
        assert((alc & 0x1Fu) == 0u); /* 0x600 (110...) vs 0x050 (000...) differs at bit 0 */
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_IDLE);
        assert(sim_trace_count_type(&trace, SIM_EV_BUS_ARB_LOST) == 1u);
        assert(sim_trace_count_type(&trace, SIM_EV_ABORT_RESOLVED_CLEAN) == 1u);

        /* Step bus further to verify controller does NOT auto-retransmit */
        sim_bus_step(&bus, 1000u);
        sim_bus_step(&bus, 1000u);
        assert(sja1000_tx_phase(&dev) == SJA1000_TX_IDLE);
        assert(sim_trace_count_type(&trace, SIM_EV_TX_ACK) == 0u);
    }

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* Fault Injection, ECC Capture, Error Counters & Bus-Off                    */
/* ========================================================================= */
static void test_fault_injection_and_bus_off(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    const sja1000_hal_t *hal;
    can_frame_t frame = make_ext_frame(0x18DAF110u, 8u, 0x50u);
    uint32_t i;

    printf("[TEST] Fault injection resilience (ECC, RXERR/TXERR, Bus-Off)...\n");

    sja1000_init(&dev);
    sim_trace_init(&trace);
    sim_bus_init(&bus, &dev, &trace);
    hal = sja1000_get_hal(&dev);

    hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_IER,
                   SJA1000_IR_TI | SJA1000_IR_BEI | SJA1000_IR_EI | SJA1000_IR_EPI);

    load_tx_buffer(hal, &frame);
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);

    /* Inject a stuff error on the first on-wire transmission */
    sim_bus_set_fault(&bus, SIM_FAULT_STUFF);
    sim_bus_step(&bus, 1000u); /* ARBITRATING */
    sim_bus_step(&bus, 1000u); /* ON_WIRE */
    sim_bus_step(&bus, 1000u); /* Fault triggers */

    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_TXERR) == 8u);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_RXERR) == 0u);
    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_ECC) ==
           (uint8_t)(SJA1000_ECC_CODE_STUFF | SJA1000_ECC_DIR_TX | SJA1000_ECC_SEG_DATA));
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_IR) & SJA1000_IR_BEI) != 0);
    /* Auto-retransmit keeps controller pending */
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_PENDING);

    /* Drive TXERR to Error Warning (96), Error Passive (128), and Bus-Off (>=256) */
    for (i = 1u; i < 32u; i++) {
        uint8_t ir;
        sim_bus_set_fault(&bus, (i % 2u == 0u) ? SIM_FAULT_CRC : SIM_FAULT_BIT);
        sim_bus_step(&bus, 1000u); /* ARBITRATING */
        sim_bus_step(&bus, 1000u); /* ON_WIRE */
        sim_bus_step(&bus, 1000u); /* Fault */
        ir = hal->read_reg(hal->user_ctx, SJA1000_REG_IR);
        if (i == 11u) {
            /* 12 * 8 = 96 -> EWLR threshold crossed */
            assert((ir & SJA1000_IR_EI) != 0);
            assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_ES) != 0);
        }
        if (i == 15u) {
            /* 16 * 8 = 128 -> Error Passive threshold crossed */
            assert((ir & SJA1000_IR_EPI) != 0);
        }
    }

    assert(hal->read_reg(hal->user_ctx, SJA1000_REG_TXERR) == 255u);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_BS) != 0);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_MOD) & SJA1000_MOD_RM) != 0);
    assert(sja1000_tx_phase(&dev) == SJA1000_TX_IDLE);
    assert(sim_trace_count_type(&trace, SIM_EV_BUS_ERROR) == 32u);

    printf("  -> PASS\n");
}

/* ========================================================================= */
/* RX Overrun & Trace Ring Capacity                                          */
/* ========================================================================= */
static void test_rx_overrun_and_trace_bounds(void)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    const sja1000_hal_t *hal;
    can_frame_t rx1 = make_std_frame(0x111u, 1u, 0x01u);
    can_frame_t rx2 = make_std_frame(0x222u, 1u, 0x02u);
    uint32_t i;

    printf("[TEST] RX overrun semantics and trace ring bounds...\n");

    sja1000_init(&dev);
    hal = sja1000_get_hal(&dev);
    hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_IER, SJA1000_IR_RI | SJA1000_IR_DOI);

    sja1000_on_receive(&dev, &rx1);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_RBS) != 0);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_DOS) == 0);

    /* Second RX before CMR.RRB triggers Data Overrun */
    sja1000_on_receive(&dev, &rx2);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & SJA1000_SR_DOS) != 0);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_IR) & SJA1000_IR_DOI) != 0);

    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_RRB | SJA1000_CMR_CDO);
    assert((hal->read_reg(hal->user_ctx, SJA1000_REG_SR) & (SJA1000_SR_RBS | SJA1000_SR_DOS)) == 0);

    /* Trace ring never overflows past SIM_TRACE_CAPACITY */
    sim_trace_init(&trace);
    for (i = 0; i < SIM_TRACE_CAPACITY + 10u; i++) {
        sim_trace_log(&trace, SIM_EV_QUEUE_SUBMIT, (uint64_t)i * 100u, 0x100u + i, 0u, 0u);
    }
    assert(trace.stored == SIM_TRACE_CAPACITY);
    assert(trace.dropped == 10u);
    assert(trace.total == SIM_TRACE_CAPACITY + 10u);
    assert(sim_trace_find(&trace, SIM_EV_QUEUE_SUBMIT) != NULL);

    printf("  -> PASS\n");
}

int main(void)
{
    printf("=== Starting SJA1000 & Virtual Bus Simulation Tests ===\n");
    test_reset_mode_and_registers();
    test_arbitration_lowest_id_wins();
    test_abort_race_matrix();
    test_fault_injection_and_bus_off();
    test_rx_overrun_and_trace_bounds();
    printf("=== All SJA1000 Simulation Tests PASSED ===\n");
    return 0;
}
