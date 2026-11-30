#include "sja1000.h"

static uint64_t dev_time(const sja1000_dev_t *dev)
{
    if (dev->time_ns == NULL) {
        return 0;
    }
    return *dev->time_ns;
}

static void log_ev(sja1000_dev_t *dev, sim_event_type_t type, uint32_t can_id, uint8_t detail)
{
    sim_trace_log(dev->trace, type, dev_time(dev), can_id, SIM_SJA1000_NODE_ID, detail);
}

static uint32_t current_tx_id(const sja1000_dev_t *dev)
{
    can_frame_t frame;

    if (!sja1000_decode_tx(dev, &frame)) {
        return 0;
    }
    return frame.can_id;
}

static void refresh_irq(sja1000_dev_t *dev)
{
    dev->irq_line = (dev->ir & dev->ier) != 0;
}

static void set_status_idle_buffer(sja1000_dev_t *dev, bool complete)
{
    dev->sr |= SJA1000_SR_TBS;
    dev->sr |= SJA1000_SR_RS;
    dev->sr &= (uint8_t)~SJA1000_SR_TS;
    if (complete) {
        dev->sr |= SJA1000_SR_TCS;
    } else {
        dev->sr &= (uint8_t)~SJA1000_SR_TCS;
    }
}

static void release_tx_buffer(sja1000_dev_t *dev, bool complete, sim_event_type_t how, uint8_t detail)
{
    uint32_t can_id = current_tx_id(dev);
    bool was_locked = (dev->sr & SJA1000_SR_TBS) == 0;

    dev->tx_phase = SJA1000_TX_IDLE;
    dev->abort_request = false;
    set_status_idle_buffer(dev, complete);
    if (was_locked) {
        dev->ir |= SJA1000_IR_TI;
        refresh_irq(dev);
    }
    if (how != (sim_event_type_t)0) {
        log_ev(dev, how, can_id, detail);
    }
}

static void update_error_status(sja1000_dev_t *dev, uint8_t previous_txerr)
{
    bool was_warn = previous_txerr >= dev->ewlr || dev->rxerr >= dev->ewlr;
    bool was_passive = previous_txerr >= SJA1000_ERR_PASSIVE_LIMIT;
    bool now_warn = dev->txerr >= dev->ewlr || dev->rxerr >= dev->ewlr;
    bool now_passive = dev->txerr >= SJA1000_ERR_PASSIVE_LIMIT;

    if (now_warn) {
        dev->sr |= SJA1000_SR_ES;
    } else {
        dev->sr &= (uint8_t)~SJA1000_SR_ES;
    }
    if (!was_warn && now_warn) {
        dev->ir |= SJA1000_IR_EI;
    }
    if (!was_passive && now_passive) {
        dev->ir |= SJA1000_IR_EPI;
    }
    refresh_irq(dev);
}

static void enter_bus_off(sja1000_dev_t *dev)
{
    dev->sr |= SJA1000_SR_BS;
    dev->sr |= SJA1000_SR_ES;
    dev->mod |= SJA1000_MOD_RM;
    dev->tx_phase = SJA1000_TX_IDLE;
    dev->abort_request = false;
    dev->sr |= SJA1000_SR_TBS;
    dev->sr &= (uint8_t)~SJA1000_SR_TS;
    dev->sr &= (uint8_t)~SJA1000_SR_TCS;
    dev->ir |= SJA1000_IR_BEI;
    refresh_irq(dev);
}

static void encode_rx(sja1000_dev_t *dev, const can_frame_t *frame)
{
    uint8_t dlc = frame->can_dlc;
    bool extended = (frame->flags & CAN_FLAG_EXTENDED) != 0;
    bool rtr = (frame->flags & CAN_FLAG_RTR) != 0;
    uint8_t i;

    if (dlc > 8u) {
        dlc = 8u;
    }

    for (i = 0; i < 13u; i++) {
        dev->rxb[i] = 0;
    }

    dev->rxb[0] = (uint8_t)(dlc & 0x0Fu);
    if (extended) {
        dev->rxb[0] |= SJA1000_FRAME_INFO_EFF;
    }
    if (rtr) {
        dev->rxb[0] |= SJA1000_FRAME_INFO_RTR;
    }

    if (!extended) {
        uint32_t id = frame->can_id & 0x7FFu;
        dev->rxb[1] = (uint8_t)(id >> 3);
        dev->rxb[2] = (uint8_t)((id & 0x07u) << 5);
        for (i = 0; i < dlc; i++) {
            dev->rxb[3u + i] = frame->data[i];
        }
    } else {
        uint32_t id = frame->can_id & 0x1FFFFFFFu;
        dev->rxb[1] = (uint8_t)(id >> 21);
        dev->rxb[2] = (uint8_t)(id >> 13);
        dev->rxb[3] = (uint8_t)(id >> 5);
        dev->rxb[4] = (uint8_t)((id & 0x1Fu) << 3);
        for (i = 0; i < dlc; i++) {
            dev->rxb[5u + i] = frame->data[i];
        }
    }
}

void sja1000_init(sja1000_dev_t *dev)
{
    uint8_t i;

    if (dev == NULL) {
        return;
    }

    dev->mod = SJA1000_MOD_RM;
    dev->sr = (uint8_t)(SJA1000_SR_TBS | SJA1000_SR_TCS | SJA1000_SR_RS | SJA1000_SR_TS);
    dev->ir = 0;
    dev->ier = 0;
    dev->btr0 = 0;
    dev->btr1 = 0;
    dev->ocr = 0;
    dev->alc = 0;
    dev->ecc = 0;
    dev->ewlr = SJA1000_EWLR_DEFAULT;
    dev->rxerr = 0;
    dev->txerr = 0;
    dev->cdr = 0x80u; /* PeliCAN mode */
    dev->rx_pending = false;
    dev->irq_line = false;
    dev->tx_phase = SJA1000_TX_IDLE;
    dev->abort_request = false;
    dev->trace = NULL;
    dev->time_ns = NULL;
    for (i = 0; i < 13u; i++) {
        dev->txb[i] = 0;
        dev->rxb[i] = 0;
    }
    for (i = 0; i < 4u; i++) {
        dev->acr[i] = 0;
        dev->amr[i] = 0xFFu;
    }

    dev->hal.user_ctx = dev;
    dev->hal.read_reg = sja1000_read_reg;
    dev->hal.write_reg = sja1000_write_reg;
}

void sja1000_bind_trace(sja1000_dev_t *dev, sim_trace_t *trace, uint64_t *time_ns)
{
    if (dev == NULL) {
        return;
    }
    dev->trace = trace;
    dev->time_ns = time_ns;
}

const sja1000_hal_t *sja1000_get_hal(sja1000_dev_t *dev)
{
    if (dev == NULL) {
        return NULL;
    }
    return &dev->hal;
}

sja1000_tx_phase_t sja1000_tx_phase(const sja1000_dev_t *dev)
{
    if (dev == NULL) {
        return SJA1000_TX_IDLE;
    }
    return dev->tx_phase;
}

bool sja1000_abort_pending(const sja1000_dev_t *dev)
{
    if (dev == NULL) {
        return false;
    }
    return dev->abort_request;
}

bool sja1000_irq_asserted(const sja1000_dev_t *dev)
{
    if (dev == NULL) {
        return false;
    }
    return dev->irq_line;
}

bool sja1000_decode_tx(const sja1000_dev_t *dev, can_frame_t *out)
{
    uint8_t info;
    uint8_t dlc;
    bool extended;
    bool rtr;
    uint8_t i;

    if (dev == NULL || out == NULL) {
        return false;
    }

    info = dev->txb[0];
    dlc = (uint8_t)(info & SJA1000_FRAME_INFO_DLC_MASK);
    extended = (info & SJA1000_FRAME_INFO_EFF) != 0;
    rtr = (info & SJA1000_FRAME_INFO_RTR) != 0;
    if (dlc > 8u) {
        dlc = 8u;
    }

    out->can_id = 0;
    out->can_dlc = dlc;
    out->flags = 0;
    out->timestamp_us = 0;
    for (i = 0; i < 8u; i++) {
        out->data[i] = 0;
    }
    if (extended) {
        out->flags |= CAN_FLAG_EXTENDED;
    }
    if (rtr) {
        out->flags |= CAN_FLAG_RTR;
    }

    if (!extended) {
        out->can_id = ((uint32_t)dev->txb[1] << 3) | ((uint32_t)dev->txb[2] >> 5);
        out->can_id &= 0x7FFu;
        for (i = 0; i < dlc; i++) {
            out->data[i] = dev->txb[3u + i];
        }
    } else {
        out->can_id = ((uint32_t)dev->txb[1] << 21) |
                      ((uint32_t)dev->txb[2] << 13) |
                      ((uint32_t)dev->txb[3] << 5) |
                      ((uint32_t)dev->txb[4] >> 3);
        out->can_id &= 0x1FFFFFFFu;
        for (i = 0; i < dlc; i++) {
            out->data[i] = dev->txb[5u + i];
        }
    }
    return true;
}

void sja1000_on_arbitration_start(sja1000_dev_t *dev)
{
    if (dev == NULL || dev->tx_phase != SJA1000_TX_PENDING) {
        return;
    }
    dev->tx_phase = SJA1000_TX_ARBITRATING;
    dev->sr |= SJA1000_SR_TS;
    dev->sr &= (uint8_t)~SJA1000_SR_RS;
    log_ev(dev, SIM_EV_BUS_ARB_START, current_tx_id(dev), 0);
}

void sja1000_on_arbitration_lost(sja1000_dev_t *dev, uint8_t bit_pos)
{
    uint32_t can_id;

    if (dev == NULL) {
        return;
    }
    if (dev->tx_phase != SJA1000_TX_ARBITRATING && dev->tx_phase != SJA1000_TX_PENDING) {
        return;
    }

    can_id = current_tx_id(dev);
    dev->alc = (uint8_t)(bit_pos & 0x1Fu);
    dev->ir |= SJA1000_IR_ALI;
    log_ev(dev, SIM_EV_BUS_ARB_LOST, can_id, dev->alc);

    if (dev->abort_request) {
        release_tx_buffer(dev, false, SIM_EV_ABORT_RESOLVED_CLEAN, dev->alc);
        return;
    }

    /* Auto-retransmission: buffer stays locked, TCS stays incomplete. */
    dev->tx_phase = SJA1000_TX_PENDING;
    dev->sr &= (uint8_t)~SJA1000_SR_TBS;
    dev->sr &= (uint8_t)~SJA1000_SR_TCS;
    dev->sr |= SJA1000_SR_TS;
    refresh_irq(dev);
}

void sja1000_on_arbitration_won(sja1000_dev_t *dev)
{
    if (dev == NULL || dev->tx_phase != SJA1000_TX_ARBITRATING) {
        return;
    }
    dev->tx_phase = SJA1000_TX_ON_BUS;
    dev->sr |= SJA1000_SR_TS;
}

void sja1000_on_transmit_ack(sja1000_dev_t *dev)
{
    sim_event_type_t how = SIM_EV_TX_ACK;

    if (dev == NULL || dev->tx_phase != SJA1000_TX_ON_BUS) {
        return;
    }

    if (dev->abort_request) {
        log_ev(dev, SIM_EV_TX_ACK, current_tx_id(dev), 0);
        how = SIM_EV_ABORT_RESOLVED_LATE;
    }
    release_tx_buffer(dev, true, how, 0);
}

void sja1000_on_transmit_error(sja1000_dev_t *dev, uint8_t ecc)
{
    uint8_t previous;
    uint16_t next;

    if (dev == NULL) {
        return;
    }
    if (dev->tx_phase != SJA1000_TX_ON_BUS && dev->tx_phase != SJA1000_TX_ARBITRATING) {
        return;
    }

    dev->ecc = ecc;
    dev->ir |= SJA1000_IR_BEI;
    log_ev(dev, SIM_EV_BUS_ERROR, current_tx_id(dev), ecc);

    previous = dev->txerr;
    next = (uint16_t)dev->txerr + 8u;
    if (next >= 256u) {
        dev->txerr = 255u;
        update_error_status(dev, previous);
        enter_bus_off(dev);
        return;
    }

    dev->txerr = (uint8_t)next;
    update_error_status(dev, previous);

    if (dev->abort_request) {
        release_tx_buffer(dev, false, SIM_EV_ABORT_RESOLVED_CLEAN, ecc);
        return;
    }

    dev->tx_phase = SJA1000_TX_PENDING;
    dev->sr &= (uint8_t)~SJA1000_SR_TBS;
    dev->sr &= (uint8_t)~SJA1000_SR_TCS;
    dev->sr |= SJA1000_SR_TS;
    refresh_irq(dev);
}

void sja1000_on_receive(sja1000_dev_t *dev, const can_frame_t *frame)
{
    if (dev == NULL || frame == NULL) {
        return;
    }
    if ((dev->mod & SJA1000_MOD_RM) != 0) {
        return;
    }

    if (dev->rx_pending) {
        dev->sr |= SJA1000_SR_DOS;
        dev->ir |= SJA1000_IR_DOI;
        refresh_irq(dev);
        return;
    }

    encode_rx(dev, frame);
    dev->rx_pending = true;
    dev->sr |= SJA1000_SR_RBS;
    dev->ir |= SJA1000_IR_RI;
    refresh_irq(dev);
}

uint8_t sja1000_read_reg(void *user_ctx, uint8_t reg_offset)
{
    sja1000_dev_t *dev = (sja1000_dev_t *)user_ctx;
    uint8_t value;

    if (dev == NULL || reg_offset >= SIM_SJA1000_REG_COUNT) {
        return 0;
    }

    switch (reg_offset) {
    case SJA1000_REG_MOD:
        return dev->mod;
    case SJA1000_REG_CMR:
        return 0;
    case SJA1000_REG_SR:
        return dev->sr;
    case SJA1000_REG_IR:
        value = dev->ir;
        dev->ir = 0;
        dev->irq_line = false;
        return value;
    case SJA1000_REG_IER:
        return dev->ier;
    case SJA1000_REG_BTR0:
        return dev->btr0;
    case SJA1000_REG_BTR1:
        return dev->btr1;
    case SJA1000_REG_OCR:
        return dev->ocr;
    case SJA1000_REG_ALC:
        return dev->alc;
    case SJA1000_REG_ECC:
        return dev->ecc;
    case SJA1000_REG_EWLR:
        return dev->ewlr;
    case SJA1000_REG_RXERR:
        return dev->rxerr;
    case SJA1000_REG_TXERR:
        return dev->txerr;
    case 0x1Fu:
        return dev->cdr;
    default:
        break;
    }

    if (reg_offset >= SJA1000_REG_TXB_BASE && reg_offset <= 0x1Cu) {
        uint8_t index = (uint8_t)(reg_offset - SJA1000_REG_TXB_BASE);
        if ((dev->mod & SJA1000_MOD_RM) != 0) {
            if (index < 4u) {
                return dev->acr[index];
            }
            if (index < 8u) {
                return dev->amr[index - 4u];
            }
            return 0;
        }
        if (dev->rx_pending) {
            return dev->rxb[index];
        }
        return dev->txb[index];
    }

    return 0;
}

static void command_transmit(sja1000_dev_t *dev)
{
    if ((dev->mod & SJA1000_MOD_RM) != 0 || (dev->mod & SJA1000_MOD_LOM) != 0) {
        return;
    }
    if ((dev->sr & SJA1000_SR_TBS) == 0) {
        return;
    }

    dev->tx_phase = SJA1000_TX_PENDING;
    dev->abort_request = false;
    dev->sr &= (uint8_t)~SJA1000_SR_TBS;
    dev->sr &= (uint8_t)~SJA1000_SR_TCS;
    dev->sr |= SJA1000_SR_TS;
    log_ev(dev, SIM_EV_HW_LOAD, current_tx_id(dev), 0);
}

static void command_abort(sja1000_dev_t *dev)
{
    uint32_t can_id;

    if ((dev->mod & SJA1000_MOD_RM) != 0) {
        return;
    }
    if (dev->tx_phase == SJA1000_TX_IDLE) {
        return;
    }

    can_id = current_tx_id(dev);
    log_ev(dev, SIM_EV_ABORT_ISSUED, can_id, 0);

    /*
     * Bus is still idle: SOF has not started, so the abort completes now.
     * Once arbitration or the data phase has started, the bus model decides
     * whether the frame is lost or finishes.
     */
    if (dev->tx_phase == SJA1000_TX_PENDING) {
        dev->abort_request = true;
        release_tx_buffer(dev, false, SIM_EV_ABORT_RESOLVED_CLEAN, 0);
        return;
    }

    dev->abort_request = true;
}

void sja1000_write_reg(void *user_ctx, uint8_t reg_offset, uint8_t val)
{
    sja1000_dev_t *dev = (sja1000_dev_t *)user_ctx;
    bool in_reset;

    if (dev == NULL || reg_offset >= SIM_SJA1000_REG_COUNT) {
        return;
    }

    in_reset = (dev->mod & SJA1000_MOD_RM) != 0;

    switch (reg_offset) {
    case SJA1000_REG_MOD:
        if ((val & SJA1000_MOD_RM) != 0 && dev->tx_phase != SJA1000_TX_IDLE) {
            dev->tx_phase = SJA1000_TX_IDLE;
            dev->abort_request = false;
            dev->sr |= SJA1000_SR_TBS;
            dev->sr &= (uint8_t)~SJA1000_SR_TS;
            dev->sr &= (uint8_t)~SJA1000_SR_TCS;
        }
        dev->mod = (uint8_t)(val & 0x1Fu);
        return;
    case SJA1000_REG_CMR:
        if ((val & SJA1000_CMR_AT) != 0 &&
            ((val & SJA1000_CMR_TR) != 0 || (val & SJA1000_CMR_SRR) != 0)) {
            command_abort(dev);
        } else {
            if ((val & SJA1000_CMR_AT) != 0) {
                command_abort(dev);
            }
            if ((val & SJA1000_CMR_TR) != 0 || (val & SJA1000_CMR_SRR) != 0) {
                command_transmit(dev);
            }
        }
        if ((val & SJA1000_CMR_RRB) != 0) {
            dev->rx_pending = false;
            dev->sr &= (uint8_t)~SJA1000_SR_RBS;
        }
        if ((val & SJA1000_CMR_CDO) != 0) {
            dev->sr &= (uint8_t)~SJA1000_SR_DOS;
        }
        return;
    case SJA1000_REG_IER:
        dev->ier = val;
        refresh_irq(dev);
        return;
    case SJA1000_REG_BTR0:
        if (in_reset) {
            dev->btr0 = val;
        }
        return;
    case SJA1000_REG_BTR1:
        if (in_reset) {
            dev->btr1 = val;
        }
        return;
    case SJA1000_REG_OCR:
        if (in_reset) {
            dev->ocr = val;
        }
        return;
    case SJA1000_REG_EWLR:
        if (in_reset) {
            dev->ewlr = val;
        }
        return;
    case 0x1Fu:
        /* PeliCAN is the only modelled register map. Bit 7 stays set. */
        dev->cdr = (uint8_t)(0x80u | (val & 0x7Fu));
        return;
    default:
        break;
    }

    if (reg_offset >= SJA1000_REG_TXB_BASE && reg_offset <= 0x1Cu) {
        uint8_t index = (uint8_t)(reg_offset - SJA1000_REG_TXB_BASE);
        if (in_reset) {
            if (index < 4u) {
                dev->acr[index] = val;
            } else if (index < 8u) {
                dev->amr[index - 4u] = val;
            }
            return;
        }
        if ((dev->sr & SJA1000_SR_TBS) == 0) {
            return;
        }
        dev->txb[index] = val;
    }
}
