#include "trace.h"

void sim_trace_init(sim_trace_t *trace)
{
    uint32_t i;
    uint32_t b;

    if (trace == NULL) {
        return;
    }

    trace->stored = 0;
    trace->dropped = 0;
    trace->total = 0;
    for (i = 0; i < SIM_TRACE_CAPACITY; i++) {
        trace->events[i].type = (sim_event_type_t)0;
        trace->events[i].timestamp_ns = 0;
        trace->events[i].can_id = 0;
        trace->events[i].flags = 0;
        trace->events[i].node_id = 0;
        trace->events[i].detail = 0;
        trace->events[i].dlc = 0;
        trace->events[i].crc15 = 0;
        trace->events[i].wire_bits = 0;
        trace->events[i].ack = 0;
        for (b = 0; b < SIM_TRACE_DATA_BYTES; b++) {
            trace->events[i].data[b] = 0;
        }
    }
}

static void store_event(sim_trace_t *trace,
                        sim_event_type_t type,
                        uint64_t timestamp_ns,
                        uint32_t can_id,
                        uint32_t flags,
                        uint8_t node_id,
                        uint8_t detail,
                        uint8_t dlc,
                        const uint8_t *data,
                        uint16_t crc15,
                        uint8_t ack,
                        uint16_t wire_bits)
{
    sim_trace_event_t *slot;
    uint8_t b;

    if (trace == NULL) {
        return;
    }

    trace->total++;
    if (trace->stored >= SIM_TRACE_CAPACITY) {
        trace->dropped++;
        return;
    }

    slot = &trace->events[trace->stored];
    slot->type = type;
    slot->timestamp_ns = timestamp_ns;
    slot->can_id = can_id;
    slot->flags = flags;
    slot->node_id = node_id;
    slot->detail = detail;
    slot->dlc = (dlc > SIM_TRACE_DATA_BYTES) ? SIM_TRACE_DATA_BYTES : dlc;
    slot->crc15 = crc15;
    slot->wire_bits = wire_bits;
    slot->ack = ack;
    for (b = 0; b < SIM_TRACE_DATA_BYTES; b++) {
        slot->data[b] = (data != NULL && b < slot->dlc) ? data[b] : 0u;
    }
    trace->stored++;
}

void sim_trace_log(sim_trace_t *trace,
                   sim_event_type_t type,
                   uint64_t timestamp_ns,
                   uint32_t can_id,
                   uint8_t node_id,
                   uint8_t detail)
{
    store_event(trace, type, timestamp_ns, can_id, 0u, node_id, detail, 0u,
                NULL, 0u, 0u, 0u);
}

void sim_trace_log_frame(sim_trace_t *trace,
                         sim_event_type_t type,
                         uint64_t timestamp_ns,
                         const can_frame_t *frame,
                         uint8_t node_id,
                         uint8_t detail)
{
    if (frame == NULL) {
        store_event(trace, type, timestamp_ns, 0u, 0u, node_id, detail, 0u,
                    NULL, 0u, 0u, 0u);
        return;
    }
    store_event(trace, type, timestamp_ns, frame->can_id, frame->flags, node_id,
                detail, frame->can_dlc, frame->data, 0u, 0u, 0u);
}

void sim_trace_log_reg(sim_trace_t *trace,
                       uint64_t timestamp_ns,
                       uint8_t reg_offset,
                       uint8_t value)
{
    store_event(trace, SIM_EV_REG_WRITE, timestamp_ns,
                (uint32_t)reg_offset, 0u, 0u, value, 0u, NULL, 0u, 0u, 0u);
}

void sim_trace_log_wire(sim_trace_t *trace,
                        sim_event_type_t type,
                        uint64_t timestamp_ns,
                        const can_frame_t *frame,
                        uint8_t node_id,
                        uint8_t detail,
                        uint16_t crc15,
                        uint8_t ack,
                        uint16_t wire_bits)
{
    if (frame == NULL) {
        store_event(trace, type, timestamp_ns, 0u, 0u, node_id, detail, 0u,
                    NULL, crc15, ack, wire_bits);
        return;
    }
    store_event(trace, type, timestamp_ns, frame->can_id, frame->flags, node_id,
                detail, frame->can_dlc, frame->data, crc15, ack, wire_bits);
}

uint32_t sim_trace_count_type(const sim_trace_t *trace, sim_event_type_t type)
{
    uint32_t i;
    uint32_t count = 0;

    if (trace == NULL) {
        return 0;
    }

    for (i = 0; i < trace->stored; i++) {
        if (trace->events[i].type == type) {
            count++;
        }
    }
    return count;
}

uint32_t sim_trace_count_node_type(const sim_trace_t *trace,
                                   sim_event_type_t type,
                                   uint8_t node_id)
{
    uint32_t i;
    uint32_t count = 0;

    if (trace == NULL) {
        return 0;
    }

    for (i = 0; i < trace->stored; i++) {
        if (trace->events[i].type == type && trace->events[i].node_id == node_id) {
            count++;
        }
    }
    return count;
}

const sim_trace_event_t *sim_trace_find(const sim_trace_t *trace,
                                        sim_event_type_t type)
{
    uint32_t i;

    if (trace == NULL) {
        return NULL;
    }

    for (i = 0; i < trace->stored; i++) {
        if (trace->events[i].type == type) {
            return &trace->events[i];
        }
    }
    return NULL;
}
