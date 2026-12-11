#ifndef SIM_WIRE_H
#define SIM_WIRE_H

#include <stdint.h>
#include <stdbool.h>
#include "../driver/can_types.h"

/**
 * ISO 11898-1 classic CAN bit-level helpers.
 *
 * These functions are pure and side-effect free: they turn a can_frame_t into
 * the exact bit sequence that a controller drives on the wire, including the
 * 15-bit CRC sequence and ISO stuffing. They exist so the trace, the visualiser
 * and the unit tests all agree on one wire representation instead of each
 * re-deriving it.
 *
 * CRC-15/CAN parameters (as transmitted on the bus):
 *   polynomial 0x4599, initial value 0, no reflection, no final XOR.
 * The catalogue check value for the ASCII string "123456789" is 0x059E and is
 * asserted by tests/sim/test_sja1000_sim.c.
 */

#define CAN_WIRE_CRC15_POLY 0x4599u

/* SOF..EOF for a stuffed 8-byte extended frame is at most 157 bits. */
#define CAN_WIRE_MAX_BITS 192u

/**
 * Compute the CRC-15 sequence over nbits bits, MSB first.
 * bits[i] must be 0 or 1. Returns a 15-bit value.
 */
uint16_t can_wire_crc15(const uint8_t *bits, uint16_t nbits);

/**
 * Build the unstuffed frame fields from SOF through the last data bit
 * (SOF, arbitration, control, DLC and DATA). Returns the bit count.
 * bits must have room for CAN_WIRE_MAX_BITS entries.
 */
uint16_t can_frame_field_bits(const can_frame_t *frame, uint8_t *bits);

/** CRC-15 over SOF..DATA of one frame. */
uint16_t can_frame_crc15(const can_frame_t *frame);

/**
 * Exact number of bits a controller drives from SOF through the end of EOF,
 * with ISO stuffing applied over SOF..CRC. The 3-bit inter-frame space is not
 * included. When crc15_out is not NULL it receives the CRC sequence.
 */
uint16_t can_frame_wire_bits(const can_frame_t *frame, uint16_t *crc15_out);

#endif /* SIM_WIRE_H */
