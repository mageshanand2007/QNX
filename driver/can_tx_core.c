#include "can_tx_core.h"

static void hw_load_and_transmit(can_tx_core_t *core, can_frame_t *frame)
{
    void *ctx = core->hal.user_ctx;
    sja1000_write_fn write_reg = core->hal.write_reg;

    bool is_eff = (frame->flags & CAN_FLAG_EXTENDED) != 0;
    bool is_rtr = (frame->flags & CAN_FLAG_RTR) != 0;
    uint8_t dlc = frame->can_dlc;
    if (dlc > 8) {
        dlc = 8;
    }

    uint8_t frame_info = dlc & SJA1000_FRAME_INFO_DLC_MASK;
    if (is_eff) {
        frame_info |= SJA1000_FRAME_INFO_EFF;
    }
    if (is_rtr) {
        frame_info |= SJA1000_FRAME_INFO_RTR;
    }

    /* Write Frame Info Byte (0x10) */
    write_reg(ctx, SJA1000_REG_TXB_BASE, frame_info);

    if (!is_eff) {
        /* Standard 11-bit Identifier Layout (0x11 - 0x12) */
        write_reg(ctx, SJA1000_REG_TXB_BASE + 1, (uint8_t)(frame->can_id >> 3));
        write_reg(ctx, SJA1000_REG_TXB_BASE + 2, (uint8_t)((frame->can_id & 0x07) << 5));

        /* Standard Data Bytes (0x13 - 0x1A) */
        for (uint8_t i = 0; i < dlc; i++) {
            write_reg(ctx, SJA1000_REG_TXB_BASE + 3 + i, frame->data[i]);
        }
    } else {
        /* Extended 29-bit Identifier Layout (0x11 - 0x14) */
        write_reg(ctx, SJA1000_REG_TXB_BASE + 1, (uint8_t)(frame->can_id >> 21));
        write_reg(ctx, SJA1000_REG_TXB_BASE + 2, (uint8_t)(frame->can_id >> 13));
        write_reg(ctx, SJA1000_REG_TXB_BASE + 3, (uint8_t)(frame->can_id >> 5));
        write_reg(ctx, SJA1000_REG_TXB_BASE + 4, (uint8_t)((frame->can_id & 0x1F) << 3));

        /* Extended Data Bytes (0x15 - 0x1C) */
        for (uint8_t i = 0; i < dlc; i++) {
            write_reg(ctx, SJA1000_REG_TXB_BASE + 5 + i, frame->data[i]);
        }
    }

    /* Command Register: Request Transmission (CMR.TR) */
    write_reg(ctx, SJA1000_REG_CMR, SJA1000_CMR_TR);

    core->hw_frame = frame;
    core->state = CAN_TX_STATE_TRANSMITTING;
}

static can_frame_t *pop_next_frame(can_tx_core_t *core, uint64_t *out_seq)
{
    if (core->policy == CAN_TX_POLICY_FIFO) {
        if (out_seq != NULL) {
            *out_seq = 0;
        }
        return can_fifo_pop(&core->fifo_queue);
    } else {
        return can_prio_pop_with_seq(&core->prio_queue, out_seq);
    }
}

static void dispatch_next_frame(can_tx_core_t *core)
{
    uint64_t next_seq = 0;
    can_frame_t *next = pop_next_frame(core, &next_seq);
    if (next != NULL) {
        core->hw_frame_seq = next_seq;
        hw_load_and_transmit(core, next);
    } else {
        core->hw_frame_seq = 0;
        core->state = CAN_TX_STATE_IDLE;
    }
}

static void requeue_aborted_frame(can_tx_core_t *core)
{
    if (core->hw_frame == NULL) {
        return;
    }
    if (core->policy == CAN_TX_POLICY_FIFO) {
        (void)can_fifo_push(&core->fifo_queue, core->hw_frame);
    } else {
        (void)can_prio_push_with_seq(&core->prio_queue, core->hw_frame, core->hw_frame_seq);
    }
    core->hw_frame = NULL;
}

can_status_t can_tx_core_init(can_tx_core_t       *core,
                              const sja1000_hal_t *hal,
                              can_tx_policy_t      policy,
                              void                *pool_mem,
                              size_t               pool_size)
{
    if (core == NULL || hal == NULL || hal->read_reg == NULL || hal->write_reg == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    if (pool_mem == NULL || pool_size == 0) {
        return CAN_STATUS_ERR_INVALID;
    }

    if (policy != CAN_TX_POLICY_FIFO &&
        policy != CAN_TX_POLICY_PRIO &&
        policy != CAN_TX_POLICY_PRIO_ABORT) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Account for 8-byte alignment padding required by frame_pool_init() */
    uintptr_t raw_addr = (uintptr_t)pool_mem;
    uintptr_t align_mask = (uintptr_t)(sizeof(uint64_t) - 1u);
    uintptr_t aligned_addr = (raw_addr + align_mask) & ~align_mask;
    size_t padding = (size_t)(aligned_addr - raw_addr);
    if (pool_size <= padding) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Calculate pool capacity that fits within aligned pool_mem */
    size_t slot_cap = (pool_size - padding) / sizeof(frame_slot_t);
    if (slot_cap > CAN_TX_CORE_MAX_FRAMES) {
        slot_cap = CAN_TX_CORE_MAX_FRAMES;
    }
    if (slot_cap == 0) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Initialize static frame pool */
    can_status_t status = frame_pool_init(&core->pool, pool_mem, pool_size, slot_cap);
    if (status != CAN_STATUS_OK) {
        return status;
    }

    /* Initialize queue structures */
    status = can_fifo_init(&core->fifo_queue, core->fifo_slots, slot_cap);
    if (status != CAN_STATUS_OK) {
        return status;
    }

    status = can_prio_init(&core->prio_queue, core->prio_nodes, slot_cap);
    if (status != CAN_STATUS_OK) {
        return status;
    }

    core->hal = *hal;
    core->policy = policy;
    core->state = CAN_TX_STATE_IDLE;
    core->hw_frame = NULL;
    core->hw_frame_seq = 0;
    core->callback = NULL;
    core->callback_user_data = NULL;

    /* Initialize statistics counters */
    core->stats.frames_enqueued = 0;
    core->stats.frames_transmitted = 0;
    core->stats.abort_requests_issued = 0;
    core->stats.aborts_successful = 0;
    core->stats.aborts_too_late = 0;
    core->stats.arbitration_losses = 0;
    core->stats.pool_exhaustion_count = 0;
    core->stats.watchdog_resets = 0;
    core->stats.max_queue_latency_us = 0;

    return CAN_STATUS_OK;
}

can_status_t can_tx_enqueue(can_tx_core_t *core, const can_frame_t *frame)
{
    if (core == NULL || frame == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Allocate slot from fixed pool */
    can_frame_t *slot = frame_pool_alloc(&core->pool);
    if (slot == NULL) {
        core->stats.pool_exhaustion_count++;
        return CAN_STATUS_ERR_FULL;
    }

    /* Copy frame payload into pool slot */
    *slot = *frame;
    core->stats.frames_enqueued++;

    /* If hardware is idle, immediately load and transmit */
    if (core->state == CAN_TX_STATE_IDLE) {
        uint8_t sr = core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_SR);
        if ((sr & SJA1000_SR_TBS) != 0) {
            core->hw_frame_seq = (core->policy == CAN_TX_POLICY_FIFO)
                                     ? 0u
                                     : core->prio_queue.next_seq++;
            hw_load_and_transmit(core, slot);
            return CAN_STATUS_OK;
        }
    }

    /* Hardware is busy; enqueue according to policy */
    if (core->policy == CAN_TX_POLICY_FIFO) {
        can_status_t q_stat = can_fifo_push(&core->fifo_queue, slot);
        if (q_stat != CAN_STATUS_OK) {
            frame_pool_free(&core->pool, slot);
            return q_stat;
        }
        return CAN_STATUS_OK;
    }

    /* Priority Policies (CAN_TX_POLICY_PRIO or CAN_TX_POLICY_PRIO_ABORT) */
    can_status_t q_stat = can_prio_push(&core->prio_queue, slot);
    if (q_stat != CAN_STATUS_OK) {
        frame_pool_free(&core->pool, slot);
        return q_stat;
    }

    /* Preemptive Abort Evaluation */
    if (core->policy == CAN_TX_POLICY_PRIO_ABORT) {
        if (core->state == CAN_TX_STATE_TRANSMITTING && core->hw_frame != NULL) {
            /* Lower ISO 11898-1 arbitration key denotes strictly higher bus priority */
            if (can_frame_prio_cmp(slot, core->hw_frame) < 0) {
                core->hal.write_reg(core->hal.user_ctx, SJA1000_REG_CMR, SJA1000_CMR_AT);
                core->stats.abort_requests_issued++;
                core->state = CAN_TX_STATE_ABORT_PENDING;
            }
        }
    }

    return CAN_STATUS_OK;
}

void can_tx_irq_handler(can_tx_core_t *core)
{
    if (core == NULL) {
        return;
    }

    uint8_t ir = core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_IR);
    uint8_t sr = core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_SR);

    if (ir & SJA1000_IR_ALI) {
        core->stats.arbitration_losses++;
    }

    bool buffer_released = (sr & SJA1000_SR_TBS) != 0;
    if (!buffer_released) {
        return;
    }

    /* State Machine Dispatch */
    if (core->state == CAN_TX_STATE_TRANSMITTING) {
        if (sr & SJA1000_SR_TCS) {
            /* Frame transmitted successfully */
            core->stats.frames_transmitted++;
            if (core->callback != NULL) {
                core->callback(core->hw_frame, CAN_TX_EVENT_COMPLETE, core->callback_user_data);
            }
        } else {
            /* Transmission aborted or error */
            if (core->callback != NULL) {
                core->callback(core->hw_frame, CAN_TX_EVENT_ERROR, core->callback_user_data);
            }
        }

        /* Retire completed frame */
        if (core->hw_frame != NULL) {
            frame_pool_free(&core->pool, core->hw_frame);
            core->hw_frame = NULL;
        }

        /* Load next pending frame */
        dispatch_next_frame(core);

    } else if (core->state == CAN_TX_STATE_ABORT_PENDING) {
        if (sr & SJA1000_SR_TCS) {
            /* Late Abort: Frame finished transmitting before abort took effect */
            core->stats.aborts_too_late++;
            core->stats.frames_transmitted++;
            if (core->callback != NULL) {
                core->callback(core->hw_frame, CAN_TX_EVENT_COMPLETE, core->callback_user_data);
            }

            if (core->hw_frame != NULL) {
                frame_pool_free(&core->pool, core->hw_frame);
                core->hw_frame = NULL;
            }
        } else {
            /* Clean Abort: Frame safely unsent */
            core->stats.aborts_successful++;
            if (core->callback != NULL) {
                core->callback(core->hw_frame, CAN_TX_EVENT_ABORTED, core->callback_user_data);
            }

            /* Preserve aborted frame at proper priority position in queue */
            requeue_aborted_frame(core);
        }

        /* Preemptively load highest-priority frame into newly released buffer */
        dispatch_next_frame(core);

    } else if (core->state == CAN_TX_STATE_IDLE) {
        /* Buffer is released and idle; check if queued frames need dispatch */
        dispatch_next_frame(core);
    }
}

can_status_t can_tx_watchdog_check(can_tx_core_t *core, uint64_t elapsed_us)
{
    if (core == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    /* Watchdog only applies while an abort is pending */
    if (core->state != CAN_TX_STATE_ABORT_PENDING) {
        return CAN_STATUS_OK;
    }

    /* 10 ms virtual-time threshold (decided) */
    if (elapsed_us < 10000u) {
        return CAN_STATUS_OK;
    }

    /*
     * If hardware already released the TX buffer (e.g., frame finished or
     * aborted just before the watchdog ran), resolve via the IRQ state machine
     * to distinguish Late Abort (SR.TCS=1) from Clean Abort (SR.TCS=0) and
     * prevent resetting the controller or re-transmitting a completed frame.
     */
    uint8_t sr = core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_SR);
    if ((sr & SJA1000_SR_TBS) != 0) {
        can_tx_irq_handler(core);
        return CAN_STATUS_OK;
    }

    /* SJA1000 soft reset (MOD.RM = 1 -> 0) to release hung TX buffer */
    uint8_t mod = core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_MOD);
    core->hal.write_reg(core->hal.user_ctx, SJA1000_REG_MOD, (uint8_t)(mod | SJA1000_MOD_RM));
    core->hal.write_reg(core->hal.user_ctx, SJA1000_REG_MOD, (uint8_t)(mod & (uint8_t)~SJA1000_MOD_RM));
    (void)core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_IR);

    /* Soft recovery: emit abort event and preserve aborted frame in queue */
    core->stats.watchdog_resets++;

    if (core->hw_frame != NULL) {
        if (core->callback != NULL) {
            core->callback(core->hw_frame, CAN_TX_EVENT_ABORTED, core->callback_user_data);
        }
        requeue_aborted_frame(core);
    }

    if ((core->hal.read_reg(core->hal.user_ctx, SJA1000_REG_SR) & SJA1000_SR_TBS) == 0) {
        core->hw_frame_seq = 0;
        core->state = CAN_TX_STATE_IDLE;
        return CAN_STATUS_ERR_HW;
    }

    /* Load next pending frame or go idle */
    dispatch_next_frame(core);

    return CAN_STATUS_OK;
}

void can_tx_register_callback(can_tx_core_t    *core,
                              can_tx_callback_t callback,
                              void             *user_data)
{
    if (core == NULL) {
        return;
    }
    core->callback = callback;
    core->callback_user_data = user_data;
}

can_status_t can_tx_get_stats(const can_tx_core_t *core, can_tx_stats_t *stats)
{
    if (core == NULL || stats == NULL) {
        return CAN_STATUS_ERR_INVALID;
    }

    *stats = core->stats;
    return CAN_STATUS_OK;
}
