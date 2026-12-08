#ifndef SIM_CAN_BUS_H
#define SIM_CAN_BUS_H

#include <stdint.h>
#include <stdbool.h>
#include "sja1000.h"
#include "trace.h"
#include "../driver/can_types.h"

#define SIM_BUS_MAX_INJECTORS 4u

/**
 * Packet exchanged between the controller model and the virtual bus.
 * Layout matches docs/INTERFACES.md section 5.1.
 */
typedef struct sim_can_bus_packet {
    uint32_t    sender_node_id;
    uint64_t    sim_timestamp_ns;
    can_frame_t frame;
} sim_can_bus_packet_t;

typedef enum sim_fault {
    SIM_FAULT_NONE = 0,
    SIM_FAULT_BIT,
    SIM_FAULT_STUFF,
    SIM_FAULT_CRC
} sim_fault_t;

typedef struct sim_injector {
    bool        active;
    uint8_t     node_id;
    can_frame_t frame;
} sim_injector_t;

typedef enum sim_bus_phase {
    SIM_BUS_PHASE_IDLE = 0,
    SIM_BUS_PHASE_ARBITRATING,
    SIM_BUS_PHASE_ON_WIRE
} sim_bus_phase_t;

/**
 * Event-stepped virtual CAN bus. Time advances only when the caller
 * steps the bus. This is not a QEMU virtual-clock model.
 */
typedef struct sim_bus {
    sja1000_dev_t   *controller;
    sim_trace_t     *trace;
    uint64_t         time_ns;
    sim_bus_phase_t  phase;
    sim_fault_t      fault;
    sim_injector_t   injectors[SIM_BUS_MAX_INJECTORS];
    bool             has_winner;
    sim_can_bus_packet_t winner;
} sim_bus_t;

void sim_bus_init(sim_bus_t *bus, sja1000_dev_t *controller, sim_trace_t *trace);

/**
 * Queue one contending frame. node_id must be non-zero and unique
 * among active injectors. Returns false if the table is full or the
 * id is invalid.
 */
bool sim_bus_inject(sim_bus_t *bus, uint8_t node_id, const can_frame_t *frame);

/** Apply a single fault on the next controller bit-time that is on the wire. */
void sim_bus_set_fault(sim_bus_t *bus, sim_fault_t fault);

/**
 * Advance one bus phase: idle to arbitration, arbitration to win/loss,
 * or on-wire to ACK / error. dt_ns is added to the virtual timestamp.
 */
void sim_bus_step(sim_bus_t *bus, uint64_t dt_ns);

const sim_can_bus_packet_t *sim_bus_winner(const sim_bus_t *bus);

#endif /* SIM_CAN_BUS_H */
