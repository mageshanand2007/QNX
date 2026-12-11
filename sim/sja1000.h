#ifndef SIM_SJA1000_H
#define SIM_SJA1000_H

#include <stdint.h>
#include <stdbool.h>
#include "trace.h"
#include "../driver/sja1000_hal.h"
#include "../driver/can_types.h"

#define SIM_SJA1000_NODE_ID 0u
#define SIM_SJA1000_REG_COUNT 32u

/** Default SJA1000 oscillator and bus speed from ARCHITECTURE.md ADR-3. */
#define SJA1000_CLOCK_HZ_DEFAULT 16000000u
#define SJA1000_BITRATE_DEFAULT  500000u
#define SJA1000_BIT_TIME_NS_DEFAULT 2000u

/**
 * Transmit phase of the single PeliCAN TX buffer.
 * PENDING means CMR.TR was accepted and SOF has not started.
 * ARBITRATING means SOF is on the wire and the winner is not known yet.
 * ON_BUS means this controller already won arbitration.
 */
typedef enum sja1000_tx_phase {
    SJA1000_TX_IDLE = 0,
    SJA1000_TX_PENDING,
    SJA1000_TX_ARBITRATING,
    SJA1000_TX_ON_BUS
} sja1000_tx_phase_t;

/**
 * Error-code capture values from the SJA1000 datasheet.
 * Direction bit ECC.5 is 1 when the error happens during transmission
 * and 0 during reception. docs/INTERFACES.md currently states the
 * opposite polarity; this model follows the datasheet.
 */
#define SJA1000_ECC_DIR_TX        0x20u
#define SJA1000_ECC_CODE_BIT      0x00u
#define SJA1000_ECC_CODE_FORM     0x40u
#define SJA1000_ECC_CODE_STUFF    0x80u
#define SJA1000_ECC_CODE_OTHER    0xC0u
#define SJA1000_ECC_SEG_ID28_21   0x03u
#define SJA1000_ECC_SEG_DATA      0x0Eu
#define SJA1000_ECC_SEG_CRC_SEQ   0x0Fu

#define SJA1000_EWLR_DEFAULT      96u
#define SJA1000_ERR_PASSIVE_LIMIT 128u

typedef struct sja1000_dev {
    uint8_t  mod;
    uint8_t  sr;
    uint8_t  ir;
    uint8_t  ier;
    uint8_t  btr0;
    uint8_t  btr1;
    uint8_t  ocr;
    uint8_t  alc;
    uint8_t  ecc;
    uint8_t  ewlr;
    uint8_t  rxerr;
    uint8_t  txerr;
    uint8_t  cdr;
    uint8_t  txb[13];
    uint8_t  rxb[13];
    uint8_t  acr[4];
    uint8_t  amr[4];
    bool     rx_pending;
    bool     irq_line;
    uint32_t bit_time_ns;
    uint16_t wire_crc15;
    uint16_t wire_bits;
    uint8_t  wire_ack;
    sja1000_tx_phase_t tx_phase;
    bool     abort_request;
    sja1000_hal_t hal;
    sim_trace_t *trace;
    uint64_t    *time_ns;
} sja1000_dev_t;

void sja1000_init(sja1000_dev_t *dev);

/**
 * Program the nominal bit timing from the controller oscillator clock and the
 * requested bus bit rate (ARCHITECTURE.md ADR-3). Chooses a baud-rate
 * prescaler in 1..64 and a total of 8..25 time quanta with a ~87.5 % sample
 * point, then writes BTR0/BTR1 exactly as the datasheet encoding requires.
 *
 * Call while the controller is in reset mode so the values stick, matching
 * the real device. Returns false when the (clock, bitrate) pair cannot be
 * represented without an out-of-range prescaler or segment.
 */
bool sja1000_init_timing(sja1000_dev_t *dev,
                         uint32_t clock_hz,
                         uint32_t bitrate_bps);

/** Nominal bit time in nanoseconds (2000 ns for 16 MHz / 500 kbps). */
uint32_t sja1000_bit_time_ns(const sja1000_dev_t *dev);

void sja1000_bind_trace(sja1000_dev_t *dev, sim_trace_t *trace, uint64_t *time_ns);

const sja1000_hal_t *sja1000_get_hal(sja1000_dev_t *dev);

uint8_t sja1000_read_reg(void *user_ctx, uint8_t reg_offset);

void sja1000_write_reg(void *user_ctx, uint8_t reg_offset, uint8_t val);

sja1000_tx_phase_t sja1000_tx_phase(const sja1000_dev_t *dev);

bool sja1000_abort_pending(const sja1000_dev_t *dev);

bool sja1000_irq_asserted(const sja1000_dev_t *dev);

bool sja1000_decode_tx(const sja1000_dev_t *dev, can_frame_t *out);

/** SOF of the current transmit attempt. Valid only from PENDING. */
void sja1000_on_arbitration_start(sja1000_dev_t *dev);

/**
 * Controller lost arbitration at bit_pos (0 = first identifier bit).
 * If CMR.AT is latched, the buffer is released and retransmission stops.
 * Otherwise the frame stays pending and will be retried.
 */
void sja1000_on_arbitration_lost(sja1000_dev_t *dev, uint8_t bit_pos);

void sja1000_on_arbitration_won(sja1000_dev_t *dev);

/**
 * Attach the wire facts of the frame that is about to complete so the TX_ACK
 * trace event carries the measured CRC, ACK slot and stuffed bit count.
 * Call immediately before sja1000_on_transmit_ack().
 */
void sja1000_set_wire_meta(sja1000_dev_t *dev,
                           uint16_t crc15,
                           uint8_t ack,
                           uint16_t wire_bits);

/** Frame fully transmitted and acknowledged. */
void sja1000_on_transmit_ack(sja1000_dev_t *dev);

/**
 * Transmit-side bus error. ecc must already include the datasheet
 * direction and error-class bits. Retransmission is suppressed when an
 * abort is latched or the controller reaches bus-off.
 */
void sja1000_on_transmit_error(sja1000_dev_t *dev, uint8_t ecc);

/** Another node won the bus. One RX slot; a second frame sets overrun. */
void sja1000_on_receive(sja1000_dev_t *dev, const can_frame_t *frame);

#endif /* SIM_SJA1000_H */
