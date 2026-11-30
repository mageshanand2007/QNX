#include "trace.h"

void sim_trace_init(sim_trace_t *trace)
{
    uint32_t i;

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
        trace->events[i].node_id = 0;
        trace->events[i].detail = 0;
    }
}

void sim_trace_log(sim_trace_t *trace,
                   sim_event_type_t type,
                   uint64_t timestamp_ns,
                   uint32_t can_id,
                   uint8_t node_id,
                   uint8_t detail)
{
    sim_trace_event_t *slot;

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
    slot->node_id = node_id;
    slot->detail = detail;
    trace->stored++;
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
