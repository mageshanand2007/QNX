#ifndef SIM_METRICS_H
#define SIM_METRICS_H

#include <stdint.h>
#include "trace.h"

/**
 * Derived metrics required by ARCHITECTURE.md section 3.2:
 * end-to-end latency, jitter, abort success ratio and priority-inversion count.
 *
 * Everything is derived from the trace ring only. Latency uses the shared
 * virtual clock (nanoseconds). Priority inversions use the raw CAN identifier
 * as the software priority key, matching docs/INTERFACES.md section 6.1.
 */
typedef struct sim_metrics {
    uint32_t queue_submits;
    uint32_t hw_loads;
    uint32_t arb_starts;
    uint32_t arb_losses;
    uint32_t aborts_issued;
    uint32_t aborts_clean;
    uint32_t aborts_late;
    uint32_t tx_acks;
    uint32_t bus_errors;
    uint32_t irq_asserts;

    uint32_t latency_samples;
    uint64_t min_latency_ns;
    uint64_t max_latency_ns;
    uint64_t jitter_ns;                 /**< max_latency_ns - min_latency_ns */

    uint32_t priority_inversions;
    uint32_t abort_success_ratio_permille;
} sim_metrics_t;

/** Recompute every metric from scratch. Safe on a NULL or empty trace. */
void sim_metrics_compute(const sim_trace_t *trace, sim_metrics_t *out);

#endif /* SIM_METRICS_H */
