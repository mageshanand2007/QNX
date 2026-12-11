#include "wire.h"

#define CAN_WIRE_TAIL_BITS 10u /* CRC delimiter + ACK + ACK delimiter + EOF(7) */

static uint16_t append_value(uint8_t *bits,
                             uint16_t count,
                             uint32_t value,
                             uint8_t nbits)
{
    uint8_t i;

    for (i = 0; i < nbits; i++) {
        if (count < CAN_WIRE_MAX_BITS) {
            bits[count] = (uint8_t)((value >> (uint8_t)(nbits - 1u - i)) & 1u);
        }
        count++;
    }
    return count;
}

uint16_t can_wire_crc15(const uint8_t *bits, uint16_t nbits)
{
    uint16_t crc = 0u;
    uint16_t i;

    if (bits == NULL) {
        return 0u;
    }

    for (i = 0u; i < nbits; i++) {
        uint16_t feedback = (uint16_t)(((crc >> 14) & 1u) ^ (bits[i] & 1u));

        crc = (uint16_t)((crc << 1) & 0x7FFFu);
        if (feedback != 0u) {
            crc = (uint16_t)(crc ^ (uint16_t)CAN_WIRE_CRC15_POLY);
        }
    }
    return (uint16_t)(crc & 0x7FFFu);
}

uint16_t can_frame_field_bits(const can_frame_t *frame, uint8_t *bits)
{
    uint16_t count = 0u;
    uint8_t dlc;
    uint8_t i;
    bool extended;
    bool rtr;

    if (frame == NULL || bits == NULL) {
        return 0u;
    }

    extended = (frame->flags & CAN_FLAG_EXTENDED) != 0;
    rtr = (frame->flags & CAN_FLAG_RTR) != 0;
    dlc = (frame->can_dlc > 8u) ? 8u : frame->can_dlc;

    count = append_value(bits, count, 0u, 1u); /* SOF (dominant) */

    if (!extended) {
        count = append_value(bits, count, frame->can_id & 0x7FFu, 11u);
        count = append_value(bits, count, rtr ? 1u : 0u, 1u); /* RTR */
        count = append_value(bits, count, 0u, 1u);            /* IDE */
        count = append_value(bits, count, 0u, 1u);            /* r0 */
    } else {
        count = append_value(bits, count, (frame->can_id >> 18) & 0x7FFu, 11u);
        count = append_value(bits, count, 1u, 1u); /* SRR */
        count = append_value(bits, count, 1u, 1u); /* IDE */
        count = append_value(bits, count, frame->can_id & 0x3FFFFu, 18u);
        count = append_value(bits, count, rtr ? 1u : 0u, 1u); /* RTR */
        count = append_value(bits, count, 0u, 1u);            /* r1 */
        count = append_value(bits, count, 0u, 1u);            /* r0 */
    }

    count = append_value(bits, count, dlc, 4u);
    if (!rtr) {
        for (i = 0u; i < dlc; i++) {
            count = append_value(bits, count, frame->data[i], 8u);
        }
    }
    return count;
}

uint16_t can_frame_crc15(const can_frame_t *frame)
{
    uint8_t bits[CAN_WIRE_MAX_BITS];
    uint16_t nbits;

    nbits = can_frame_field_bits(frame, bits);
    return can_wire_crc15(bits, nbits);
}

uint16_t can_frame_wire_bits(const can_frame_t *frame, uint16_t *crc15_out)
{
    uint8_t stream[CAN_WIRE_MAX_BITS];
    uint16_t nbits;
    uint16_t crc;
    uint16_t total = 0u;
    uint16_t i;
    uint8_t last = 0u;
    uint8_t run = 0u;
    bool have_last = false;

    nbits = can_frame_field_bits(frame, stream);
    if ((uint16_t)(nbits + 15u) > CAN_WIRE_MAX_BITS) {
        return 0u;
    }

    crc = can_wire_crc15(stream, nbits);
    if (crc15_out != NULL) {
        *crc15_out = crc;
    }

    /* CRC sequence is transmitted MSB first and is itself subject to stuffing. */
    for (i = 0u; i < 15u; i++) {
        stream[nbits + i] = (uint8_t)((crc >> (14u - i)) & 1u);
    }
    nbits = (uint16_t)(nbits + 15u);

    for (i = 0u; i < nbits; i++) {
        uint8_t b = stream[i];

        total++;
        if (!have_last || b != last) {
            last = b;
            run = 1u;
            have_last = true;
        } else {
            run++;
        }
        if (run == 5u) {
            total++; /* inserted stuff bit */
            last = (uint8_t)(b ? 0u : 1u);
            run = 1u;
        }
    }

    return (uint16_t)(total + CAN_WIRE_TAIL_BITS);
}
