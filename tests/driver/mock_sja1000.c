#include <string.h>
#include "mock_sja1000.h"

static void decode_tx_buffer(mock_sja1000_t *mock)
{
    uint8_t fi = mock->regs[SJA1000_REG_TXB_BASE];
    bool is_eff = (fi & SJA1000_FRAME_INFO_EFF) != 0;
    bool is_rtr = (fi & SJA1000_FRAME_INFO_RTR) != 0;
    uint8_t dlc = fi & SJA1000_FRAME_INFO_DLC_MASK;
    if (dlc > 8) {
        dlc = 8;
    }

    mock->last_tx_frame.can_dlc = dlc;
    mock->last_tx_frame.flags = 0;
    if (is_eff) {
        mock->last_tx_frame.flags |= CAN_FLAG_EXTENDED;
    }
    if (is_rtr) {
        mock->last_tx_frame.flags |= CAN_FLAG_RTR;
    }

    if (!is_eff) {
        /* Standard 11-bit ID */
        uint32_t id_high = (uint32_t)mock->regs[SJA1000_REG_TXB_BASE + 1];
        uint32_t id_low  = (uint32_t)mock->regs[SJA1000_REG_TXB_BASE + 2] >> 5;
        mock->last_tx_frame.can_id = (id_high << 3) | id_low;

        for (uint8_t i = 0; i < dlc; i++) {
            mock->last_tx_frame.data[i] = mock->regs[SJA1000_REG_TXB_BASE + 3 + i];
        }
    } else {
        /* Extended 29-bit ID */
        uint32_t b1 = (uint32_t)mock->regs[SJA1000_REG_TXB_BASE + 1];
        uint32_t b2 = (uint32_t)mock->regs[SJA1000_REG_TXB_BASE + 2];
        uint32_t b3 = (uint32_t)mock->regs[SJA1000_REG_TXB_BASE + 3];
        uint32_t b4 = (uint32_t)mock->regs[SJA1000_REG_TXB_BASE + 4] >> 3;
        mock->last_tx_frame.can_id = (b1 << 21) | (b2 << 13) | (b3 << 5) | b4;

        for (uint8_t i = 0; i < dlc; i++) {
            mock->last_tx_frame.data[i] = mock->regs[SJA1000_REG_TXB_BASE + 5 + i];
        }
    }
}

static uint8_t mock_read(void *user_ctx, uint8_t reg_offset)
{
    mock_sja1000_t *mock = (mock_sja1000_t *)user_ctx;
    if (reg_offset >= MOCK_SJA1000_REG_COUNT) {
        return 0xFFu;
    }

    uint8_t val = mock->regs[reg_offset];

    /* Reading IR in SJA1000 clears interrupt flags */
    if (reg_offset == SJA1000_REG_IR) {
        mock->regs[SJA1000_REG_IR] = 0;
    }

    return val;
}

static void mock_write(void *user_ctx, uint8_t reg_offset, uint8_t val)
{
    mock_sja1000_t *mock = (mock_sja1000_t *)user_ctx;
    if (reg_offset >= MOCK_SJA1000_REG_COUNT) {
        return;
    }

    if (reg_offset == SJA1000_REG_MOD) {
        if ((val & SJA1000_MOD_RM) != 0) {
            if ((mock->regs[SJA1000_REG_MOD] & SJA1000_MOD_RM) == 0) {
                mock->reset_count++;
            }
            /* Soft reset releases TX buffer and clears TCS/TS (matches sim/sja1000.c) */
            if (!mock->stuck_tbs) {
                mock->regs[SJA1000_REG_SR] |= SJA1000_SR_TBS;
            }
            mock->regs[SJA1000_REG_SR] &= (uint8_t)~(SJA1000_SR_TCS | SJA1000_SR_TS);
        }
        mock->regs[SJA1000_REG_MOD] = (uint8_t)(val & 0x1Fu);
        return;
    }

    if (reg_offset == SJA1000_REG_CMR) {
        if ((mock->regs[SJA1000_REG_MOD] & SJA1000_MOD_RM) != 0) {
            return;
        }
        if (val & SJA1000_CMR_TR) {
            mock->tr_count++;
            /* Buffer locked upon transmission request */
            mock->regs[SJA1000_REG_SR] &= (uint8_t)~SJA1000_SR_TBS;
            mock->regs[SJA1000_REG_SR] &= (uint8_t)~SJA1000_SR_TCS;
            decode_tx_buffer(mock);
        }
        if (val & SJA1000_CMR_AT) {
            mock->at_count++;
        }
        mock->regs[SJA1000_REG_CMR] = val;
        return;
    }

    mock->regs[reg_offset] = val;
}

void mock_sja1000_init(mock_sja1000_t *mock)
{
    if (mock == NULL) {
        return;
    }

    memset(mock, 0, sizeof(*mock));
    mock->hal.user_ctx = mock;
    mock->hal.read_reg = mock_read;
    mock->hal.write_reg = mock_write;

    /* Initial SJA1000 state: Buffer empty and released (TBS=1, TCS=1) */
    mock->regs[SJA1000_REG_SR] = SJA1000_SR_TBS | SJA1000_SR_TCS;
}

const sja1000_hal_t *mock_sja1000_get_hal(mock_sja1000_t *mock)
{
    return mock ? &mock->hal : NULL;
}

void mock_sja1000_trigger_tx_complete(mock_sja1000_t *mock)
{
    if (mock == NULL) {
        return;
    }
    mock->regs[SJA1000_REG_SR] |= (SJA1000_SR_TBS | SJA1000_SR_TCS);
    mock->regs[SJA1000_REG_IR] |= SJA1000_IR_TI;
}

void mock_sja1000_trigger_abort_clean(mock_sja1000_t *mock)
{
    if (mock == NULL) {
        return;
    }
    mock->regs[SJA1000_REG_SR] |= SJA1000_SR_TBS;
    mock->regs[SJA1000_REG_SR] &= (uint8_t)~SJA1000_SR_TCS;
    mock->regs[SJA1000_REG_IR] |= SJA1000_IR_TI;
}

void mock_sja1000_trigger_abort_too_late(mock_sja1000_t *mock)
{
    if (mock == NULL) {
        return;
    }
    /* Frame completed transmission on bus before abort took effect */
    mock->regs[SJA1000_REG_SR] |= (SJA1000_SR_TBS | SJA1000_SR_TCS);
    mock->regs[SJA1000_REG_IR] |= SJA1000_IR_TI;
}

void mock_sja1000_trigger_abort_arb_loss(mock_sja1000_t *mock, uint8_t alc_bit)
{
    if (mock == NULL) {
        return;
    }
    mock->regs[SJA1000_REG_SR] |= SJA1000_SR_TBS;
    mock->regs[SJA1000_REG_SR] &= (uint8_t)~SJA1000_SR_TCS;
    mock->regs[SJA1000_REG_ALC] = alc_bit;
    mock->regs[SJA1000_REG_IR] |= (SJA1000_IR_TI | SJA1000_IR_ALI);
}
