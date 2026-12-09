#ifndef MOCK_SJA1000_H
#define MOCK_SJA1000_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "../../driver/can_types.h"
#include "../../driver/sja1000_hal.h"

#define MOCK_SJA1000_REG_COUNT 32

typedef struct mock_sja1000 {
    uint8_t       regs[MOCK_SJA1000_REG_COUNT];
    sja1000_hal_t hal;

    /* Telemetry / inspection counters */
    uint32_t      tr_count;      /**< Count of CMR.TR commands issued */
    uint32_t      at_count;      /**< Count of CMR.AT commands issued */
    uint32_t      reset_count;   /**< Count of MOD.RM 0->1 soft resets */
    bool          stuck_tbs;     /**< Fault flag: keep SR.TBS=0 across MOD.RM reset */
    can_frame_t   last_tx_frame; /**< Last frame loaded into TXB registers */
} mock_sja1000_t;

/**
 * @brief Initialize the mock SJA1000 controller.
 */
void mock_sja1000_init(mock_sja1000_t *mock);

/**
 * @brief Get the configured HAL descriptor for this mock.
 */
const sja1000_hal_t *mock_sja1000_get_hal(mock_sja1000_t *mock);

/**
 * @brief Simulate normal transmission completion.
 * Sets SR.TBS=1, SR.TCS=1, IR.TI=1.
 */
void mock_sja1000_trigger_tx_complete(mock_sja1000_t *mock);

/**
 * @brief Simulate clean hardware abort.
 * Sets SR.TBS=1, SR.TCS=0, IR.TI=1.
 */
void mock_sja1000_trigger_abort_clean(mock_sja1000_t *mock);

/**
 * @brief Simulate late abort (frame finished transmitting before abort could stop it).
 * Sets SR.TBS=1, SR.TCS=1, IR.TI=1.
 */
void mock_sja1000_trigger_abort_too_late(mock_sja1000_t *mock);

/**
 * @brief Simulate abort resolving on arbitration loss.
 * Sets SR.TBS=1, SR.TCS=0, ALC=alc_bit, IR.TI=1, IR.ALI=1.
 */
void mock_sja1000_trigger_abort_arb_loss(mock_sja1000_t *mock, uint8_t alc_bit);

#endif /* MOCK_SJA1000_H */
