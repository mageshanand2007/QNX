#include "can_bus.h"

#define SIM_ARB_BITS 32u

static void clear_winner(sim_bus_t *bus)
{
    uint8_t i;

    bus->has_winner = false;
    bus->winner.sender_node_id = 0;
    bus->winner.sim_timestamp_ns = 0;
    bus->winner.frame.can_id = 0;
    bus->winner.frame.can_dlc = 0;
    bus->winner.frame.flags = 0;
    bus->winner.frame.timestamp_us = 0;
    for (i = 0; i < 8u; i++) {
        bus->winner.frame.data[i] = 0;
    }
}

void sim_bus_init(sim_bus_t *bus, sja1000_dev_t *controller, sim_trace_t *trace)
{
    uint8_t i;

    if (bus == NULL) {
        return;
    }

    bus->controller = controller;
    bus->trace = trace;
    bus->time_ns = 0;
    bus->phase = SIM_BUS_PHASE_IDLE;
    bus->fault = SIM_FAULT_NONE;
    bus->has_winner = false;
    for (i = 0; i < SIM_BUS_MAX_INJECTORS; i++) {
        bus->injectors[i].active = false;
        bus->injectors[i].node_id = 0;
    }
    clear_winner(bus);
    if (controller != NULL) {
        sja1000_bind_trace(controller, trace, &bus->time_ns);
    }
}

bool sim_bus_inject(sim_bus_t *bus, uint8_t node_id, const can_frame_t *frame)
{
    uint8_t i;
    int free_slot = -1;

    if (bus == NULL || frame == NULL || node_id == SIM_SJA1000_NODE_ID) {
        return false;
    }

    for (i = 0; i < SIM_BUS_MAX_INJECTORS; i++) {
        if (bus->injectors[i].active && bus->injectors[i].node_id == node_id) {
            bus->injectors[i].frame = *frame;
            return true;
        }
        if (!bus->injectors[i].active && free_slot < 0) {
            free_slot = (int)i;
        }
    }

    if (free_slot < 0) {
        return false;
    }

    bus->injectors[free_slot].active = true;
    bus->injectors[free_slot].node_id = node_id;
    bus->injectors[free_slot].frame = *frame;
    return true;
}

void sim_bus_set_fault(sim_bus_t *bus, sim_fault_t fault)
{
    if (bus == NULL) {
        return;
    }
    bus->fault = fault;
}

const sim_can_bus_packet_t *sim_bus_winner(const sim_bus_t *bus)
{
    if (bus == NULL || !bus->has_winner) {
        return NULL;
    }
    return &bus->winner;
}

static void append_bit(uint8_t *bits, uint8_t *count, uint8_t bit)
{
    if (*count >= SIM_ARB_BITS) {
        return;
    }
    bits[*count] = (uint8_t)(bit & 1u);
    (*count)++;
}

static void arbitration_bits(const can_frame_t *frame, uint8_t *bits, uint8_t *count)
{
    bool extended = (frame->flags & CAN_FLAG_EXTENDED) != 0;
    bool rtr = (frame->flags & CAN_FLAG_RTR) != 0;
    uint8_t i;

    *count = 0;
    if (!extended) {
        uint32_t id = frame->can_id & 0x7FFu;
        for (i = 0; i < 11u; i++) {
            append_bit(bits, count, (uint8_t)((id >> (10u - i)) & 1u));
        }
        append_bit(bits, count, rtr ? 1u : 0u);
        return;
    }

    {
        uint32_t id = frame->can_id & 0x1FFFFFFFu;
        uint32_t base = (id >> 18) & 0x7FFu;
        for (i = 0; i < 11u; i++) {
            append_bit(bits, count, (uint8_t)((base >> (10u - i)) & 1u));
        }
        append_bit(bits, count, 1u); /* SRR */
        append_bit(bits, count, 1u); /* IDE */
        for (i = 0; i < 18u; i++) {
            append_bit(bits, count, (uint8_t)((id >> (17u - i)) & 1u));
        }
        append_bit(bits, count, rtr ? 1u : 0u);
    }
}

typedef struct sim_contender {
    bool        active;
    bool        is_controller;
    uint8_t     node_id;
    can_frame_t frame;
    uint8_t     bits[SIM_ARB_BITS];
    uint8_t     nbits;
} sim_contender_t;

static void publish_winner(sim_bus_t *bus, const sim_contender_t *winner)
{
    bus->has_winner = true;
    bus->winner.sender_node_id = winner->node_id;
    bus->winner.sim_timestamp_ns = bus->time_ns;
    bus->winner.frame = winner->frame;
    if (!winner->is_controller && bus->controller != NULL) {
        sja1000_on_receive(bus->controller, &winner->frame);
    }
}

static uint8_t fault_ecc(sim_fault_t fault)
{
    if (fault == SIM_FAULT_STUFF) {
        return (uint8_t)(SJA1000_ECC_CODE_STUFF | SJA1000_ECC_DIR_TX | SJA1000_ECC_SEG_DATA);
    }
    if (fault == SIM_FAULT_CRC) {
        return (uint8_t)(SJA1000_ECC_CODE_OTHER | SJA1000_ECC_DIR_TX | SJA1000_ECC_SEG_CRC_SEQ);
    }
    return (uint8_t)(SJA1000_ECC_CODE_BIT | SJA1000_ECC_DIR_TX | SJA1000_ECC_SEG_ID28_21);
}

static void deactivate_injector(sim_bus_t *bus, uint8_t node_id)
{
    uint8_t i;

    for (i = 0; i < SIM_BUS_MAX_INJECTORS; i++) {
        if (bus->injectors[i].active && bus->injectors[i].node_id == node_id) {
            bus->injectors[i].active = false;
        }
    }
}

static void resolve_arbitration(sim_bus_t *bus)
{
    sim_contender_t nodes[1u + SIM_BUS_MAX_INJECTORS];
    uint8_t count = 0;
    uint8_t i;
    uint8_t bit;
    uint8_t max_bits = 0;
    bool any_dominant;
    can_frame_t self_frame;

    if (bus->controller != NULL &&
        sja1000_decode_tx(bus->controller, &self_frame) &&
        (sja1000_tx_phase(bus->controller) == SJA1000_TX_ARBITRATING)) {
        nodes[count].active = true;
        nodes[count].is_controller = true;
        nodes[count].node_id = SIM_SJA1000_NODE_ID;
        nodes[count].frame = self_frame;
        arbitration_bits(&nodes[count].frame, nodes[count].bits, &nodes[count].nbits);
        if (nodes[count].nbits > max_bits) {
            max_bits = nodes[count].nbits;
        }
        count++;
    }

    for (i = 0; i < SIM_BUS_MAX_INJECTORS; i++) {
        if (!bus->injectors[i].active) {
            continue;
        }
        nodes[count].active = true;
        nodes[count].is_controller = false;
        nodes[count].node_id = bus->injectors[i].node_id;
        nodes[count].frame = bus->injectors[i].frame;
        arbitration_bits(&nodes[count].frame, nodes[count].bits, &nodes[count].nbits);
        if (nodes[count].nbits > max_bits) {
            max_bits = nodes[count].nbits;
        }
        count++;
    }

    if (count == 0u) {
        bus->phase = SIM_BUS_PHASE_IDLE;
        return;
    }

    for (bit = 0; bit < max_bits; bit++) {
        any_dominant = false;
        for (i = 0; i < count; i++) {
            uint8_t level = 1u;
            if (!nodes[i].active) {
                continue;
            }
            if (bit < nodes[i].nbits) {
                level = nodes[i].bits[bit];
            }
            if (level == 0u) {
                any_dominant = true;
            }
        }
        if (!any_dominant) {
            continue;
        }
        for (i = 0; i < count; i++) {
            uint8_t level = 1u;
            if (!nodes[i].active) {
                continue;
            }
            if (bit < nodes[i].nbits) {
                level = nodes[i].bits[bit];
            }
            if (level != 0u) {
                nodes[i].active = false;
                if (nodes[i].is_controller && bus->controller != NULL) {
                    sja1000_on_arbitration_lost(bus->controller, bit);
                }
            }
        }
    }

    bus->phase = SIM_BUS_PHASE_IDLE;
    for (i = 0; i < count; i++) {
        if (!nodes[i].active) {
            continue;
        }
        if (nodes[i].is_controller && bus->controller != NULL) {
            sja1000_on_arbitration_won(bus->controller);
            bus->phase = SIM_BUS_PHASE_ON_WIRE;
            return;
        }
    }

    for (i = 0; i < count; i++) {
        if (!nodes[i].active || nodes[i].is_controller) {
            continue;
        }
        publish_winner(bus, &nodes[i]);
        deactivate_injector(bus, nodes[i].node_id);
        bus->phase = SIM_BUS_PHASE_IDLE;
        return;
    }
}

void sim_bus_step(sim_bus_t *bus, uint64_t dt_ns)
{
    sja1000_tx_phase_t phase;

    if (bus == NULL || bus->controller == NULL) {
        return;
    }

    bus->time_ns += dt_ns;
    phase = sja1000_tx_phase(bus->controller);

    if (bus->phase == SIM_BUS_PHASE_IDLE) {
        bool injector_ready = false;
        uint8_t i;

        if (phase == SJA1000_TX_PENDING) {
            sja1000_on_arbitration_start(bus->controller);
            bus->phase = SIM_BUS_PHASE_ARBITRATING;
            return;
        }
        for (i = 0; i < SIM_BUS_MAX_INJECTORS; i++) {
            if (bus->injectors[i].active) {
                injector_ready = true;
            }
        }
        if (injector_ready) {
            bus->phase = SIM_BUS_PHASE_ARBITRATING;
        }
        return;
    }

    if (bus->phase == SIM_BUS_PHASE_ARBITRATING) {
        resolve_arbitration(bus);
        return;
    }

    if (bus->phase == SIM_BUS_PHASE_ON_WIRE) {
        can_frame_t frame;

        if (bus->fault != SIM_FAULT_NONE) {
            uint8_t ecc = fault_ecc(bus->fault);
            bus->fault = SIM_FAULT_NONE;
            sja1000_on_transmit_error(bus->controller, ecc);
            bus->phase = SIM_BUS_PHASE_IDLE;
            return;
        }
        if (sja1000_decode_tx(bus->controller, &frame)) {
            bus->has_winner = true;
            bus->winner.sender_node_id = SIM_SJA1000_NODE_ID;
            bus->winner.sim_timestamp_ns = bus->time_ns;
            bus->winner.frame = frame;
        }
        sja1000_on_transmit_ack(bus->controller);
        bus->phase = SIM_BUS_PHASE_IDLE;
    }
}
