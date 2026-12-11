/*
 * Deterministic SJA1000 + virtual bus scenario that writes the trace ring as
 * NDJSON so the host visualiser (scripts/run_sim_view.py) can replay it.
 *
 * This program is a Member 1 (simulation) test-side tool. It is not part of
 * the driver core and is never linked into the QNX guest.
 *
 * Scenario:
 *   A. FIFO-style inversion: urgent 0x050 is submitted first, low 0x400 is
 *      transmitted first, so the urgent frame is overtaken.
 *   B. Low 0x401 loses arbitration twice against 0x100 / 0x180; CMR.AT is
 *      issued while the frame is arbitrating, which is abort-race Case C.
 *   C. Urgent 0x050 is loaded, wins against 0x200 and is acknowledged.
 *
 * Usage: sim_demo [output.ndjson]
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>

#include "../../sim/sja1000.h"
#include "../../sim/can_bus.h"
#include "../../sim/metrics.h"
#include "../../sim/trace.h"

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
        hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 1u),
                       (uint8_t)(frame->can_id >> 3));
        hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 2u),
                       (uint8_t)((frame->can_id & 0x07u) << 5));
        for (i = 0; i < dlc; i++) {
            hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 3u + i),
                           frame->data[i]);
        }
    } else {
        hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 1u),
                       (uint8_t)(frame->can_id >> 21));
        hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 2u),
                       (uint8_t)(frame->can_id >> 13));
        hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 3u),
                       (uint8_t)(frame->can_id >> 5));
        hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 4u),
                       (uint8_t)((frame->can_id & 0x1Fu) << 3));
        for (i = 0; i < dlc; i++) {
            hal->write_reg(hal->user_ctx, (uint8_t)(SJA1000_REG_TXB_BASE + 5u + i),
                           frame->data[i]);
        }
    }
}

static can_frame_t make_frame(uint32_t id, uint8_t dlc, uint8_t seed, uint32_t flags)
{
    can_frame_t f;
    uint8_t i;

    memset(&f, 0, sizeof(f));
    f.can_id = id;
    f.can_dlc = dlc;
    f.flags = flags;
    for (i = 0; i < dlc && i < 8u; i++) {
        f.data[i] = (uint8_t)(seed + i);
    }
    return f;
}

static const char *event_name(sim_event_type_t type)
{
    switch (type) {
    case SIM_EV_QUEUE_SUBMIT:         return "queue_submit";
    case SIM_EV_HW_LOAD:              return "hw_load";
    case SIM_EV_BUS_ARB_START:        return "arb_start";
    case SIM_EV_BUS_ARB_LOST:         return "arb_lost";
    case SIM_EV_ABORT_ISSUED:         return "abort_issued";
    case SIM_EV_ABORT_RESOLVED_CLEAN: return "abort_clean";
    case SIM_EV_ABORT_RESOLVED_LATE:  return "abort_late";
    case SIM_EV_TX_ACK:               return "tx_ack";
    case SIM_EV_BUS_ERROR:            return "bus_error";
    case SIM_EV_IRQ_ASSERT:           return "irq_assert";
    case SIM_EV_REG_WRITE:            return "reg_write";
    default:                          return "unknown";
    }
}

static int write_trace(const sim_trace_t *trace,
                       const sim_metrics_t *m,
                       uint32_t bit_time_ns,
                       const char *path)
{
    FILE *fp;
    uint32_t i;
    uint8_t b;

    fp = fopen(path, "w");
    if (fp == NULL) {
        fprintf(stderr, "[SIM-DEMO] cannot open %s\n", path);
        return 1;
    }

    fprintf(fp,
            "{\"ev\":\"meta\",\"clock_hz\":%u,\"bitrate_bps\":%u,"
            "\"bit_time_ns\":%u,\"events\":%u,\"dropped\":%u}\n",
            (unsigned)SJA1000_CLOCK_HZ_DEFAULT,
            (unsigned)SJA1000_BITRATE_DEFAULT,
            (unsigned)bit_time_ns,
            (unsigned)trace->stored, (unsigned)trace->dropped);

    for (i = 0; i < trace->stored; i++) {
        const sim_trace_event_t *ev = &trace->events[i];

        fprintf(fp,
                "{\"t_ns\":%llu,\"ev\":\"%s\",\"node\":%u,\"id\":%u,"
                "\"flags\":%u,\"detail\":%u,\"dlc\":%u,\"data\":[",
                (unsigned long long)ev->timestamp_ns,
                event_name(ev->type),
                (unsigned)ev->node_id,
                (unsigned)ev->can_id,
                (unsigned)ev->flags,
                (unsigned)ev->detail,
                (unsigned)ev->dlc);
        for (b = 0; b < ev->dlc; b++) {
            fprintf(fp, "%s%u", (b == 0u) ? "" : ",", (unsigned)ev->data[b]);
        }
        fprintf(fp, "],\"crc15\":%u,\"ack\":%u,\"wire_bits\":%u}\n",
                (unsigned)ev->crc15, (unsigned)ev->ack,
                (unsigned)ev->wire_bits);
    }

    fprintf(fp,
            "{\"ev\":\"summary\",\"queue_submits\":%u,\"hw_loads\":%u,"
            "\"arb_starts\":%u,\"arb_losses\":%u,\"aborts_issued\":%u,"
            "\"aborts_clean\":%u,\"aborts_late\":%u,\"tx_acks\":%u,"
            "\"bus_errors\":%u,\"irq_asserts\":%u,\"latency_samples\":%u,"
            "\"min_latency_ns\":%llu,\"max_latency_ns\":%llu,\"jitter_ns\":%llu,"
            "\"priority_inversions\":%u,\"abort_success_ratio_permille\":%u}\n",
            (unsigned)m->queue_submits, (unsigned)m->hw_loads,
            (unsigned)m->arb_starts, (unsigned)m->arb_losses,
            (unsigned)m->aborts_issued, (unsigned)m->aborts_clean,
            (unsigned)m->aborts_late, (unsigned)m->tx_acks,
            (unsigned)m->bus_errors, (unsigned)m->irq_asserts,
            (unsigned)m->latency_samples,
            (unsigned long long)m->min_latency_ns,
            (unsigned long long)m->max_latency_ns,
            (unsigned long long)m->jitter_ns,
            (unsigned)m->priority_inversions,
            (unsigned)m->abort_success_ratio_permille);

    fclose(fp);
    return 0;
}

int main(int argc, char **argv)
{
    sja1000_dev_t dev;
    sim_trace_t trace;
    sim_bus_t bus;
    sim_metrics_t m;
    const sja1000_hal_t *hal;
    const char *path = (argc > 1) ? argv[1] : "build/sim/sim-trace.ndjson";

    can_frame_t f_urgent = make_frame(0x050u, 2u, 0x10u, 0u);
    can_frame_t f_low400 = make_frame(0x400u, 8u, 0x20u, 0u);
    can_frame_t f_low401 = make_frame(0x401u, 8u, 0x30u, 0u);
    can_frame_t bg100 = make_frame(0x100u, 4u, 0x40u, 0u);
    can_frame_t bg180 = make_frame(0x180u, 4u, 0x50u, 0u);
    can_frame_t bg200 = make_frame(0x200u, 4u, 0x60u, 0u);
    can_frame_t bg500 = make_frame(0x500u, 8u, 0x70u, 0u);

    sja1000_init(&dev);
    sim_trace_init(&trace);
    sim_bus_init(&bus, &dev, &trace);
    hal = sja1000_get_hal(&dev);

    /* Program 500 kbps nominal timing while the controller is in reset. */
    if (!sja1000_init_timing(&dev, SJA1000_CLOCK_HZ_DEFAULT, SJA1000_BITRATE_DEFAULT)) {
        fprintf(stderr, "[SIM-DEMO] unsupported bit timing\n");
        return 1;
    }
    hal->write_reg(hal->user_ctx, SJA1000_REG_MOD, 0x00u);
    hal->write_reg(hal->user_ctx, SJA1000_REG_IER,
                   (uint8_t)(SJA1000_IR_TI | SJA1000_IR_ALI | SJA1000_IR_BEI |
                             SJA1000_IR_RI | SJA1000_IR_EI));

    /* ---- Phase A: FIFO-style inversion (urgent submitted first) ---- */
    sim_trace_log(&trace, SIM_EV_QUEUE_SUBMIT, bus.time_ns, 0x050u, 0u, 0u);
    sim_trace_log(&trace, SIM_EV_QUEUE_SUBMIT, bus.time_ns, 0x400u, 0u, 0u);

    load_tx_buffer(hal, &f_low400);
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
    (void)sim_bus_inject(&bus, 1u, &bg500);

    sim_bus_step(&bus, 1000u); /* IDLE -> ARBITRATING */
    sim_bus_step(&bus, 1000u); /* 0x400 beats 0x500 */
    sim_bus_step(&bus, 1000u); /* ON_WIRE -> ACK */

    /* ---- Phase B: low frame loses twice, then abort-race Case C ---- */
    load_tx_buffer(hal, &f_low401);
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
    (void)sim_bus_inject(&bus, 1u, &bg100);

    sim_bus_step(&bus, 1000u); /* ARB start: 0x401 vs 0x100 */
    sim_bus_step(&bus, 1000u); /* 0x401 loses */

    (void)sim_bus_inject(&bus, 2u, &bg180);
    sim_bus_step(&bus, 1000u); /* ARB start: 0x401 vs 0x180 */

    /* Abort while the controller is arbitrating: Case C (loss during abort). */
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_AT);
    sim_bus_step(&bus, 1000u); /* 0x401 loses again, abort resolves clean */

    /* ---- Phase C: urgent frame preempts and wins ---- */
    load_tx_buffer(hal, &f_urgent);
    hal->write_reg(hal->user_ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);
    (void)sim_bus_inject(&bus, 3u, &bg200);

    sim_bus_step(&bus, 1000u); /* ARB start: 0x050 vs 0x200 */
    sim_bus_step(&bus, 1000u); /* 0x050 wins */
    sim_bus_step(&bus, 1000u); /* ON_WIRE -> ACK */

    sim_metrics_compute(&trace, &m);
    if (write_trace(&trace, &m, sja1000_bit_time_ns(&dev), path) != 0) {
        return 1;
    }

    printf("{\"ev\":\"meta\",\"clock_hz\":%u,\"bitrate_bps\":%u,"
           "\"bit_time_ns\":%u,\"events\":%u,\"dropped\":%u}\n",
           (unsigned)SJA1000_CLOCK_HZ_DEFAULT,
           (unsigned)SJA1000_BITRATE_DEFAULT,
           (unsigned)sja1000_bit_time_ns(&dev),
           (unsigned)trace.stored, (unsigned)trace.dropped);
    printf("{\"ev\":\"summary\",\"queue_submits\":%u,\"hw_loads\":%u,"
           "\"arb_starts\":%u,\"arb_losses\":%u,\"aborts_issued\":%u,"
           "\"aborts_clean\":%u,\"aborts_late\":%u,\"tx_acks\":%u,"
           "\"bus_errors\":%u,\"irq_asserts\":%u,\"latency_samples\":%u,"
           "\"min_latency_ns\":%llu,\"max_latency_ns\":%llu,\"jitter_ns\":%llu,"
           "\"priority_inversions\":%u,\"abort_success_ratio_permille\":%u}\n",
           (unsigned)m.queue_submits, (unsigned)m.hw_loads,
           (unsigned)m.arb_starts, (unsigned)m.arb_losses,
           (unsigned)m.aborts_issued, (unsigned)m.aborts_clean,
           (unsigned)m.aborts_late, (unsigned)m.tx_acks,
           (unsigned)m.bus_errors, (unsigned)m.irq_asserts,
           (unsigned)m.latency_samples,
           (unsigned long long)m.min_latency_ns,
           (unsigned long long)m.max_latency_ns,
           (unsigned long long)m.jitter_ns,
           (unsigned)m.priority_inversions,
           (unsigned)m.abort_success_ratio_permille);
    return 0;
}
