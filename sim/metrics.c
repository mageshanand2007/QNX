#include "metrics.h"
#include "sja1000.h"

#define SIM_METRICS_MAX_PENDING   8u
#define SIM_METRICS_MAX_SUBMITS   64u

typedef struct pending_load {
    uint8_t  used;
    uint8_t  node_id;
    uint32_t can_id;
    uint64_t loaded_ns;
} pending_load_t;

typedef struct submit_entry {
    uint32_t can_id;
    uint8_t  acked;
} submit_entry_t;

static void pending_set(pending_load_t *pending,
                        uint8_t node_id,
                        uint32_t can_id,
                        uint64_t loaded_ns,
                        bool overwrite_time)
{
    uint32_t i;

    for (i = 0; i < SIM_METRICS_MAX_PENDING; i++) {
        if (pending[i].used &&
            pending[i].node_id == node_id &&
            pending[i].can_id == can_id) {
            if (overwrite_time) {
                pending[i].loaded_ns = loaded_ns;
            }
            return;
        }
    }
    for (i = 0; i < SIM_METRICS_MAX_PENDING; i++) {
        if (!pending[i].used) {
            pending[i].used = 1;
            pending[i].node_id = node_id;
            pending[i].can_id = can_id;
            pending[i].loaded_ns = loaded_ns;
            return;
        }
    }
}

void sim_metrics_compute(const sim_trace_t *trace, sim_metrics_t *out)
{
    pending_load_t pending[SIM_METRICS_MAX_PENDING];
    submit_entry_t submits[SIM_METRICS_MAX_SUBMITS];
    uint32_t submit_count = 0;
    uint32_t i;
    uint32_t j;

    if (out == NULL) {
        return;
    }

    out->queue_submits = 0;
    out->hw_loads = 0;
    out->arb_starts = 0;
    out->arb_losses = 0;
    out->aborts_issued = 0;
    out->aborts_clean = 0;
    out->aborts_late = 0;
    out->tx_acks = 0;
    out->bus_errors = 0;
    out->irq_asserts = 0;
    out->latency_samples = 0;
    out->min_latency_ns = 0;
    out->max_latency_ns = 0;
    out->jitter_ns = 0;
    out->priority_inversions = 0;
    out->abort_success_ratio_permille = 0;

    for (i = 0; i < SIM_METRICS_MAX_PENDING; i++) {
        pending[i].used = 0;
        pending[i].node_id = 0;
        pending[i].can_id = 0;
        pending[i].loaded_ns = 0;
    }
    for (i = 0; i < SIM_METRICS_MAX_SUBMITS; i++) {
        submits[i].can_id = 0;
        submits[i].acked = 0;
    }

    if (trace == NULL) {
        return;
    }

    for (i = 0; i < trace->stored; i++) {
        const sim_trace_event_t *ev = &trace->events[i];

        switch (ev->type) {
        case SIM_EV_QUEUE_SUBMIT:
            out->queue_submits++;
            if (submit_count < SIM_METRICS_MAX_SUBMITS) {
                submits[submit_count].can_id = ev->can_id;
                submits[submit_count].acked = 0;
                submit_count++;
            }
            break;

        case SIM_EV_HW_LOAD:
            out->hw_loads++;
            pending_set(pending, ev->node_id, ev->can_id, ev->timestamp_ns, true);
            break;

        case SIM_EV_BUS_ARB_START:
            out->arb_starts++;
            pending_set(pending, ev->node_id, ev->can_id, ev->timestamp_ns, false);
            break;

        case SIM_EV_BUS_ARB_LOST:
            out->arb_losses++;
            break;

        case SIM_EV_ABORT_ISSUED:
            out->aborts_issued++;
            break;

        case SIM_EV_ABORT_RESOLVED_CLEAN:
            out->aborts_clean++;
            break;

        case SIM_EV_ABORT_RESOLVED_LATE:
            out->aborts_late++;
            break;

        case SIM_EV_TX_ACK: {
            uint64_t latency = 0;
            bool have_latency = false;

            out->tx_acks++;

            for (j = 0; j < SIM_METRICS_MAX_PENDING; j++) {
                if (pending[j].used &&
                    pending[j].node_id == ev->node_id &&
                    pending[j].can_id == ev->can_id) {
                    if (ev->timestamp_ns >= pending[j].loaded_ns) {
                        latency = ev->timestamp_ns - pending[j].loaded_ns;
                        have_latency = true;
                    }
                    pending[j].used = 0;
                    break;
                }
            }

            if (have_latency) {
                if (out->latency_samples == 0u || latency < out->min_latency_ns) {
                    out->min_latency_ns = latency;
                }
                if (latency > out->max_latency_ns) {
                    out->max_latency_ns = latency;
                }
                out->latency_samples++;
            }

            /*
             * Priority inversion: this driver frame was acknowledged while an
             * earlier submission with a smaller raw identifier is still
             * waiting. Only controller acknowledgements participate; bus
             * injectors have no QUEUE_SUBMIT record.
             */
            if (ev->node_id == SIM_SJA1000_NODE_ID) {
                for (j = 0; j < submit_count; j++) {
                    if (!submits[j].acked && submits[j].can_id == ev->can_id) {
                        submits[j].acked = 1;
                        break;
                    }
                }
                for (j = 0; j < submit_count; j++) {
                    if (!submits[j].acked && submits[j].can_id < ev->can_id) {
                        out->priority_inversions++;
                        break;
                    }
                }
            }
            break;
        }

        case SIM_EV_BUS_ERROR:
            out->bus_errors++;
            break;

        case SIM_EV_IRQ_ASSERT:
            out->irq_asserts++;
            break;

        default:
            break;
        }
    }

    if (out->latency_samples > 1u) {
        out->jitter_ns = out->max_latency_ns - out->min_latency_ns;
    }
    if (out->aborts_issued > 0u) {
        out->abort_success_ratio_permille =
            (out->aborts_clean * 1000u) / out->aborts_issued;
    }
}
