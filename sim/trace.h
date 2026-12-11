#ifndef SIM_TRACE_H
#define SIM_TRACE_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "../driver/can_types.h"

/**
 * Event identifiers from docs/INTERFACES.md section 5.2.
 *
 * SIM_EV_BUS_ERROR, SIM_EV_IRQ_ASSERT and SIM_EV_REG_WRITE are local probe
 * extensions. They are appended after the shared contract values so the
 * contract numbering is never disturbed, and they are not part of the shared
 * interface.
 * SIM_EV_IRQ_ASSERT records a real controller interrupt-line assertion
 * (irq_line 0 -> 1), not a fictitious ISR entry probe.
 * SIM_EV_REG_WRITE records one physical write to a PeliCAN register, with the
 * register offset in can_id and the written byte in detail. It exists so a
 * host instrument can show the real register timeline.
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
    SIM_EV_BUS_ERROR            = 9,
    SIM_EV_IRQ_ASSERT           = 10,
    SIM_EV_REG_WRITE            = 11
} sim_event_type_t;

#define SIM_TRACE_CAPACITY 128u
#define SIM_TRACE_DATA_BYTES 8u

typedef struct sim_trace_event {
    sim_event_type_t type;
    uint64_t         timestamp_ns;
    uint32_t         can_id;
    uint32_t         flags;   /**< CAN_FLAG_* snapshot at event time */
    uint8_t          node_id;
    uint8_t          detail;
    uint8_t          dlc;     /**< payload length, 0 when the event has no frame */
    uint8_t          data[SIM_TRACE_DATA_BYTES];
    /**
     * Wire-level facts for a completed frame (SIM_EV_TX_ACK):
     * the ISO 11898-1 CRC sequence, whether a modelled receiver drove the ACK
     * slot dominant, and the exact stuffed bit count from SOF through EOF.
     * Zero on events that do not carry a completed frame.
     */
    uint16_t         crc15;
    uint16_t         wire_bits;
    uint8_t          ack;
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
 * and the call returns immediately. flags is recorded as 0.
 */
void sim_trace_log(sim_trace_t *trace,
                   sim_event_type_t type,
                   uint64_t timestamp_ns,
                   uint32_t can_id,
                   uint8_t node_id,
                   uint8_t detail);

/**
 * Append one event while recording the frame format flags (EFF/RTR), the DLC
 * and the payload bytes, so a trace consumer can reconstruct the complete
 * on-wire frame without reaching back into the controller model.
 */
void sim_trace_log_frame(sim_trace_t *trace,
                         sim_event_type_t type,
                         uint64_t timestamp_ns,
                         const can_frame_t *frame,
                         uint8_t node_id,
                         uint8_t detail);

/** Record one PeliCAN register write: offset in can_id, value in detail. */
void sim_trace_log_reg(sim_trace_t *trace,
                       uint64_t timestamp_ns,
                       uint8_t reg_offset,
                       uint8_t value);

/**
 * Append a completed-frame event together with its measured wire facts:
 * CRC-15, ACK slot level (1 = driven dominant by a modelled receiver) and the
 * exact stuffed bit count from SOF through EOF.
 */
void sim_trace_log_wire(sim_trace_t *trace,
                        sim_event_type_t type,
                        uint64_t timestamp_ns,
                        const can_frame_t *frame,
                        uint8_t node_id,
                        uint8_t detail,
                        uint16_t crc15,
                        uint8_t ack,
                        uint16_t wire_bits);

uint32_t sim_trace_count_type(const sim_trace_t *trace, sim_event_type_t type);

/** Count events of one type emitted by one node (e.g. controller-only ACKs). */
uint32_t sim_trace_count_node_type(const sim_trace_t *trace,
                                   sim_event_type_t type,
                                   uint8_t node_id);

const sim_trace_event_t *sim_trace_find(const sim_trace_t *trace,
                                        sim_event_type_t type);

#endif /* SIM_TRACE_H */
