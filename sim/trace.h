#ifndef SIM_TRACE_H
#define SIM_TRACE_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/**
 * Event identifiers from docs/INTERFACES.md section 5.2.
 * SIM_EV_BUS_ERROR is a probe record for ECC captures. It is not part of
 * the shared interface contract.
 */
typedef enum sim_event_type {
    SIM_EV_QUEUE_SUBMIT         = 1,
    SIM_EV_HW_LOAD              = 2,
    SIM_EV_BUS_ARB_START        = 3,
    SIM_EV_BUS_ARB_LOST         = 4,
    SIM_EV_ABORT_ISSUED         = 5,
    SIM_EV_ABORT_RESOLVED_CLEAN = 6,
    SIM_EV_ABORT_RESOLVED_LATE  = 7,
    SIM_EV_TX_ACK               = 8,
    SIM_EV_BUS_ERROR            = 9
} sim_event_type_t;

#define SIM_TRACE_CAPACITY 128u

typedef struct sim_trace_event {
    sim_event_type_t type;
    uint64_t         timestamp_ns;
    uint32_t         can_id;
    uint8_t          node_id;
    uint8_t          detail;
} sim_trace_event_t;

typedef struct sim_trace {
    sim_trace_event_t events[SIM_TRACE_CAPACITY];
    uint32_t          stored;
    uint32_t          dropped;
    uint32_t          total;
} sim_trace_t;

void sim_trace_init(sim_trace_t *trace);

/**
 * Append one event. If the ring is full the event is counted as dropped
 * and the call returns immediately.
 */
void sim_trace_log(sim_trace_t *trace,
                   sim_event_type_t type,
                   uint64_t timestamp_ns,
                   uint32_t can_id,
                   uint8_t node_id,
                   uint8_t detail);

uint32_t sim_trace_count_type(const sim_trace_t *trace, sim_event_type_t type);

const sim_trace_event_t *sim_trace_find(const sim_trace_t *trace,
                                        sim_event_type_t type);

#endif /* SIM_TRACE_H */
