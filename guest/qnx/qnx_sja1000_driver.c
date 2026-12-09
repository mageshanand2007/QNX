/**
 * @file qnx_sja1000_driver.c
 * @brief QNX 8.0 CAN-DDK resource manager shim for SJA1000 (kvaser_pci in QEMU).
 *
 * Bridges QNX libcan (can_resmgr_init / can_resmgr_attach_intr) and QNX PCI
 * services to the portable C99 CAN TX Core (driver/can_tx_core.h).
 *
 * QNX 8.0 Note: Uses pulse-based can_resmgr_attach_intr() -> event_handler()
 * rather than legacy InterruptAttach() ISRs.
 */

#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <hw/inout.h>
#include <hw/libcan.h>
#include <pci/pci.h>
#include <sys/can_dcmd.h>
#include <sys/mman.h>
#include <sys/neutrino.h>

#include "can_tx_core.h"

/* QEMU kvaser_pci SJA1000 PCI IDs and S5920 bridge registers */
#define KVASER_PCI_VID                  0x10e8u
#define KVASER_PCI_DID                  0x8406u
#define S5920_INTCSR_OFFSET             0x38u
#define S5920_INTCSR_ADDON_INTENABLE_M  0x2000u

/* SJA1000 PeliCAN registers not already defined in driver/sja1000_hal.h */
#define SJA1000_REG_CDR                 0x1Fu
#define SJA1000_CDR_PELICAN             0x80u
#define SJA1000_IER_ALL                 0xEFu

/* Pulse code used with can_resmgr_attach_intr() */
#define SJA1000_INTR_PULSE_CODE         (_PULSE_CODE_MINAVAIL + 1)

#define QNX_CAN_MSGQ_SIZE               64u
#define QNX_CAN_WAITQ_SIZE              16u
#define ABORT_WATCHDOG_TIMEOUT_US       10000ULL

typedef struct qnx_sja_ctx {
    pci_devhdl_t    pci_hdl;
    pci_irq_t       irq;
    int             intr_id;
    bool            is_io_bar;
    uintptr_t       s5920_base;
    uint64_t        s5920_size;
    uintptr_t       sja_base;
    uint64_t        sja_size;

    can_tx_core_t   core;
    uint8_t         pool_mem[(CAN_TX_CORE_MAX_FRAMES * sizeof(frame_slot_t)) + sizeof(uint64_t)];
    pthread_mutex_t lock;
    pthread_cond_t  wd_cond;
    pthread_t       wd_thread;
    bool            wd_running;
    bool            abort_armed;
    uint64_t        abort_start_us;
    struct timespec abort_deadline;

    CANDEV          tx_dev;
    CANDEV          rx_dev;
    int             verbosity;
    uint64_t        tx_complete_count;
    uint64_t        tx_abort_count;
    uint64_t        tx_error_count;
} qnx_sja_ctx_t;

static qnx_sja_ctx_t *g_ctx = NULL;

static uint64_t timespec_to_us(const struct timespec *ts)
{
    return ((uint64_t)ts->tv_sec * 1000000ULL) + ((uint64_t)ts->tv_nsec / 1000ULL);
}

static struct timespec timespec_add_us(struct timespec ts, uint64_t add_us)
{
    uint64_t total_nsec = (uint64_t)ts.tv_nsec + (add_us * 1000ULL);
    ts.tv_sec += (time_t)(total_nsec / 1000000000ULL);
    ts.tv_nsec = (long)(total_nsec % 1000000000ULL);
    return ts;
}

static uint64_t get_monotonic_us(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0u;
    }
    return timespec_to_us(&ts);
}

static uint64_t compute_abort_elapsed_us(const qnx_sja_ctx_t *ctx)
{
    uint64_t now_us = get_monotonic_us();
    return (now_us >= ctx->abort_start_us) ? (now_us - ctx->abort_start_us) : 0u;
}

/* Caller must hold ctx->lock */
static void update_abort_tracking(qnx_sja_ctx_t *ctx)
{
    if (ctx->core.state == CAN_TX_STATE_ABORT_PENDING) {
        if (!ctx->abort_armed) {
            struct timespec now_ts;
            if (clock_gettime(CLOCK_MONOTONIC, &now_ts) == 0) {
                ctx->abort_start_us = timespec_to_us(&now_ts);
                ctx->abort_deadline = timespec_add_us(now_ts, ABORT_WATCHDOG_TIMEOUT_US);
                ctx->abort_armed = true;
                pthread_cond_signal(&ctx->wd_cond);
            }
        }
    } else if (ctx->abort_armed) {
        ctx->abort_armed = false;
        pthread_cond_signal(&ctx->wd_cond);
    }
}

static void *watchdog_thread_fn(void *arg)
{
    qnx_sja_ctx_t *ctx = (qnx_sja_ctx_t *)arg;

    if (ThreadCtl(_NTO_TCTL_IO_PRIV, NULL) == -1) {
        (void)ThreadCtl(_NTO_TCTL_IO, NULL);
    }

    pthread_mutex_lock(&ctx->lock);
    while (ctx->wd_running) {
        while (ctx->wd_running && !ctx->abort_armed) {
            pthread_cond_wait(&ctx->wd_cond, &ctx->lock);
        }
        if (!ctx->wd_running) {
            break;
        }
        struct timespec deadline = ctx->abort_deadline;
        int wrc = pthread_cond_timedwait(&ctx->wd_cond, &ctx->lock, &deadline);
        if (wrc != 0 && wrc != ETIMEDOUT) {
            break;
        }

        if (ctx->wd_running && ctx->abort_armed &&
            ctx->core.state == CAN_TX_STATE_ABORT_PENDING) {
            uint64_t elapsed_us = compute_abort_elapsed_us(ctx);
            if (elapsed_us >= ABORT_WATCHDOG_TIMEOUT_US) {
                can_tx_watchdog_check(&ctx->core, elapsed_us);
                update_abort_tracking(ctx);
            }
        }
    }
    pthread_mutex_unlock(&ctx->lock);
    return NULL;
}

static uint8_t qnx_hal_read_reg(void *user_ctx, uint8_t reg_offset)
{
    const qnx_sja_ctx_t *ctx = (const qnx_sja_ctx_t *)user_ctx;
    if (ctx->is_io_bar) {
        return in8(ctx->sja_base + (uintptr_t)reg_offset);
    }
    return *((volatile uint8_t *)(ctx->sja_base + (uintptr_t)reg_offset));
}

static void qnx_hal_write_reg(void *user_ctx, uint8_t reg_offset, uint8_t val)
{
    const qnx_sja_ctx_t *ctx = (const qnx_sja_ctx_t *)user_ctx;
    if (ctx->is_io_bar) {
        out8(ctx->sja_base + (uintptr_t)reg_offset, val);
    } else {
        *((volatile uint8_t *)(ctx->sja_base + (uintptr_t)reg_offset)) = val;
    }
}

static void qnx_tx_event_cb(const can_frame_t *frame, can_tx_event_t event, void *user_data)
{
    qnx_sja_ctx_t *ctx = (qnx_sja_ctx_t *)user_data;
    uint64_t now_us = get_monotonic_us();
    uint64_t lat_us = (now_us >= frame->timestamp_us) ? (now_us - frame->timestamp_us) : 0u;

    if (event == CAN_TX_EVENT_COMPLETE) {
        ctx->tx_complete_count++;
        if (ctx->verbosity > 0) {
            printf("{\"ev\":\"tx_done\",\"id\":%u,\"t_us\":%" PRIu64 ",\"lat_us\":%" PRIu64 "}\n",
                   frame->can_id, now_us, lat_us);
            fflush(stdout);
        }
    } else if (event == CAN_TX_EVENT_ABORTED) {
        ctx->tx_abort_count++;
        if (ctx->verbosity > 0) {
            printf("{\"ev\":\"tx_aborted\",\"id\":%u,\"t_us\":%" PRIu64 "}\n",
                   frame->can_id, now_us);
            fflush(stdout);
        }
    } else {
        ctx->tx_error_count++;
        if (ctx->verbosity > 0) {
            printf("{\"ev\":\"tx_err\",\"id\":%u,\"t_us\":%" PRIu64 "}\n",
                   frame->can_id, now_us);
            fflush(stdout);
        }
    }
}

static void convert_qnx_msg_to_frame(const CAN_MSG *qmsg, can_frame_t *out)
{
    memset(out, 0, sizeof(*out));
    out->can_id = qmsg->mid;
    out->can_dlc = (qmsg->len > 8u) ? 8u : qmsg->len;
    memcpy(out->data, qmsg->dat, out->can_dlc);
    if (qmsg->ext.is_extended_mid != 0u) {
        out->flags |= CAN_FLAG_EXTENDED;
    }
    if (qmsg->ext.is_remote_frame != 0u) {
        out->flags |= CAN_FLAG_RTR;
    }
    out->timestamp_us = get_monotonic_us();
}

static void drain_tx_queue_and_enqueue(qnx_sja_ctx_t *ctx, CANDEV *cdev)
{
    canmsg_t *elem;
    while ((elem = canmsg_dequeue_element(cdev->msg_queue)) != NULL) {
        can_frame_t frame;
        convert_qnx_msg_to_frame(&elem->cmsg, &frame);
        canmsg_queue_element(cdev->free_queue, elem);

        pthread_mutex_lock(&ctx->lock);
        can_status_t st = can_tx_enqueue(&ctx->core, &frame);
        update_abort_tracking(ctx);
        pthread_mutex_unlock(&ctx->lock);

        if (st != CAN_STATUS_OK && ctx->verbosity > 0) {
            can_slogf(_SLOG_ERROR, "dev-can-sja1000: can_tx_enqueue failed (%d) for id=0x%x",
                      (int)st, frame.can_id);
        }
    }
}

static void qnx_can_transmit(CANDEV *cdev)
{
    if (g_ctx == NULL || cdev == NULL) {
        return;
    }
    if (g_ctx->verbosity >= 2) {
        printf("dev-can-sja1000: qnx_can_transmit called\n");
        fflush(stdout);
    }
    drain_tx_queue_and_enqueue(g_ctx, cdev);
}

static void qnx_can_transmit_raw(CANDEV *cdev, CAN_MSG msg)
{
    (void)cdev;
    if (g_ctx == NULL) {
        return;
    }
    if (g_ctx->verbosity >= 2) {
        printf("dev-can-sja1000: qnx_can_transmit_raw id=0x%x\n", msg.mid);
        fflush(stdout);
    }
    can_frame_t frame;
    convert_qnx_msg_to_frame(&msg, &frame);

    pthread_mutex_lock(&g_ctx->lock);
    can_tx_enqueue(&g_ctx->core, &frame);
    update_abort_tracking(g_ctx);
    pthread_mutex_unlock(&g_ctx->lock);
}

static void qnx_can_receive_raw(CANDEV *cdev, CAN_MSG msg, uint32_t is_blocking)
{
    (void)cdev;
    (void)msg;
    (void)is_blocking;
}

static int qnx_can_devctl(CANDEV *cdev, io_devctl_t *msg)
{
    (void)cdev;
    if (g_ctx == NULL || msg == NULL) {
        errno = EINVAL;
        return -1;
    }

    if ((uint32_t)msg->i.dcmd == (uint32_t)CAN_DEVCTL_SET_PRIO) {
        const uint32_t *pval = (const uint32_t *)_DEVCTL_DATA(msg->i);
        can_tx_policy_t next_policy = (can_tx_policy_t)(*pval);
        if (next_policy > CAN_TX_POLICY_PRIO_ABORT) {
            errno = EINVAL;
            return -1;
        }
        sja1000_hal_t hal = {
            .user_ctx = g_ctx,
            .read_reg = qnx_hal_read_reg,
            .write_reg = qnx_hal_write_reg,
        };
        pthread_mutex_lock(&g_ctx->lock);
        if (g_ctx->core.state != CAN_TX_STATE_IDLE ||
            !frame_pool_is_empty(&g_ctx->core.pool) ||
            (qnx_hal_read_reg(g_ctx, SJA1000_REG_SR) & SJA1000_SR_TBS) == 0u) {
            pthread_mutex_unlock(&g_ctx->lock);
            errno = EBUSY;
            return -1;
        }
        can_status_t ist = can_tx_core_init(&g_ctx->core, &hal, next_policy,
                                            g_ctx->pool_mem, sizeof(g_ctx->pool_mem));
        if (ist == CAN_STATUS_OK) {
            can_tx_register_callback(&g_ctx->core, qnx_tx_event_cb, g_ctx);
            g_ctx->tx_complete_count = 0u;
            g_ctx->tx_abort_count = 0u;
            g_ctx->tx_error_count = 0u;
        }
        update_abort_tracking(g_ctx);
        pthread_mutex_unlock(&g_ctx->lock);
        if (ist != CAN_STATUS_OK) {
            errno = EIO;
            return -1;
        }
        return EOK;
    }

    if ((uint32_t)msg->i.dcmd == (uint32_t)CAN_DEVCTL_GET_STATS) {
        CAN_DEVCTL_STATS *dstats = (CAN_DEVCTL_STATS *)_DEVCTL_DATA(msg->o);
        can_tx_stats_t cstats;

        pthread_mutex_lock(&g_ctx->lock);
        can_tx_get_stats(&g_ctx->core, &cstats);
        pthread_mutex_unlock(&g_ctx->lock);

        memset(dstats, 0, sizeof(*dstats));
        dstats->transmitted_frames = cstats.frames_transmitted;
        dstats->total_interrupts = (uint32_t)(g_ctx->tx_complete_count + g_ctx->tx_error_count);
        dstats->tx_interrupts = (uint32_t)g_ctx->tx_complete_count;
        /* Report policy abort/arbitration telemetry on console */
        if (g_ctx->verbosity > 0) {
            printf("{\"ev\":\"driver_stats\",\"policy\":%d,\"enqueued\":%u,\"tx\":%u,"
                   "\"abort_req\":%u,\"abort_ok\":%u,\"abort_late\":%u,\"arb_lost\":%u,\"wd_reset\":%u}\n",
                   (int)g_ctx->core.policy, cstats.frames_enqueued, cstats.frames_transmitted,
                   cstats.abort_requests_issued, cstats.aborts_successful,
                   cstats.aborts_too_late, cstats.arbitration_losses, cstats.watchdog_resets);
            fflush(stdout);
        }
        return (int)sizeof(*dstats);
    }

    /* libcan falls through to built-in CAN_DEVCTL_* handlers when <= 0 and errno == ENOTSUP */
    errno = ENOTSUP;
    return -1;
}

static CANDEV *qnx_can_event_handler(void *const hdl, const int code)
{
    qnx_sja_ctx_t *ctx = (qnx_sja_ctx_t *)hdl;
    if (ctx == NULL || code != SJA1000_INTR_PULSE_CODE) {
        return NULL;
    }
    if (ctx->verbosity >= 2) {
        printf("dev-can-sja1000: event_handler code=%d SR=0x%02x\n",
               code, qnx_hal_read_reg(ctx, SJA1000_REG_SR));
        fflush(stdout);
    }

    pthread_mutex_lock(&ctx->lock);
    can_tx_irq_handler(&ctx->core);

    /* Watchdog: check actual elapsed monotonic time since CMR.AT */
    if (ctx->core.state == CAN_TX_STATE_ABORT_PENDING && ctx->abort_armed) {
        can_tx_watchdog_check(&ctx->core, compute_abort_elapsed_us(ctx));
    }
    update_abort_tracking(ctx);

    /* Drain any RX buffer frame so RBS does not stall the controller */
    while ((qnx_hal_read_reg(ctx, SJA1000_REG_SR) & SJA1000_SR_RBS) != 0u) {
        qnx_hal_write_reg(ctx, SJA1000_REG_CMR, SJA1000_CMR_RRB);
    }
    pthread_mutex_unlock(&ctx->lock);

    InterruptUnmask(ctx->irq, ctx->intr_id);
    return NULL;
}

static int init_pci_kvaser(qnx_sja_ctx_t *ctx)
{
    pci_bdf_t bdf = pci_device_find(0u, KVASER_PCI_VID, KVASER_PCI_DID, PCI_CCODE_ANY);
    if (bdf == PCI_BDF_NONE) {
        fprintf(stderr, "dev-can-sja1000: kvaser_pci (10e8:8406) not found on PCI bus\n");
        return -1;
    }

    pci_err_t perr = PCI_ERR_OK;
    ctx->pci_hdl = pci_device_attach(bdf, pci_attachFlags_DEFAULT, &perr);
    if (ctx->pci_hdl == NULL || perr != PCI_ERR_OK) {
        fprintf(stderr, "dev-can-sja1000: pci_device_attach failed (err=%d: %s)\n",
                (int)perr, pci_strerror(perr));
        return -1;
    }

    pci_ba_t bas[6];
    int_t nba = 6;
    perr = pci_device_read_ba(ctx->pci_hdl, &nba, bas, pci_reqType_e_UNSPECIFIED);
    if (perr != PCI_ERR_OK || nba < 2) {
        fprintf(stderr, "dev-can-sja1000: pci_device_read_ba failed (err=%d, nba=%d)\n",
                (int)perr, nba);
        return -1;
    }

    int_t nirq = 1;
    perr = pci_device_read_irq(ctx->pci_hdl, &nirq, &ctx->irq);
    if (perr != PCI_ERR_OK || nirq < 1 || ctx->irq < 0) {
        fprintf(stderr, "dev-can-sja1000: pci_device_read_irq failed (err=%d)\n", (int)perr);
        return -1;
    }

    /* Map BAR 0 (S5920 PCI bridge) and BAR 1 (SJA1000 controller) */
    ctx->s5920_size = bas[0].size;
    ctx->sja_size = bas[1].size;
    ctx->is_io_bar = (bas[1].type == pci_asType_e_IO);

    if (bas[0].type == pci_asType_e_IO) {
        ctx->s5920_base = mmap_device_io((size_t)bas[0].size, bas[0].addr);
    } else {
        ctx->s5920_base = (uintptr_t)mmap_device_memory(
            NULL, (size_t)bas[0].size, PROT_READ | PROT_WRITE | PROT_NOCACHE, 0, bas[0].addr);
    }

    if (ctx->is_io_bar) {
        ctx->sja_base = mmap_device_io((size_t)bas[1].size, bas[1].addr);
    } else {
        ctx->sja_base = (uintptr_t)mmap_device_memory(
            NULL, (size_t)bas[1].size, PROT_READ | PROT_WRITE | PROT_NOCACHE, 0, bas[1].addr);
    }

    if (ctx->s5920_base == (uintptr_t)MAP_DEVICE_FAILED ||
        ctx->sja_base == (uintptr_t)MAP_DEVICE_FAILED) {
        perror("dev-can-sja1000: mmap_device_io/memory");
        return -1;
    }

    /* Enable S5920 add-on PCI interrupt forwarding */
    if (bas[0].type == pci_asType_e_IO) {
        uint32_t intcsr = in32(ctx->s5920_base + S5920_INTCSR_OFFSET);
        out32(ctx->s5920_base + S5920_INTCSR_OFFSET, intcsr | S5920_INTCSR_ADDON_INTENABLE_M);
    }

    return 0;
}

static void init_sja1000_pelican(qnx_sja_ctx_t *ctx)
{
    /* Enter Reset Mode, enable PeliCAN, configure 500 kbps (16 MHz), leave Reset Mode */
    qnx_hal_write_reg(ctx, SJA1000_REG_MOD, SJA1000_MOD_RM);
    qnx_hal_write_reg(ctx, SJA1000_REG_CDR, SJA1000_CDR_PELICAN);
    qnx_hal_write_reg(ctx, 0x06u, 0x00u); /* BTR0: BRP=0, SJW=0 */
    qnx_hal_write_reg(ctx, 0x07u, 0x1Cu); /* BTR1: 500 kbps @ 16 MHz */
    qnx_hal_write_reg(ctx, 0x08u, 0x1Au); /* OCR: normal output */
    qnx_hal_write_reg(ctx, SJA1000_REG_IER, SJA1000_IER_ALL);
    qnx_hal_write_reg(ctx, SJA1000_REG_MOD, 0x00u);
    (void)qnx_hal_read_reg(ctx, SJA1000_REG_IR);
}

static can_tx_policy_t parse_policy(const char *s)
{
    if (strcmp(s, "fifo") == 0) {
        return CAN_TX_POLICY_FIFO;
    }
    if (strcmp(s, "prio") == 0) {
        return CAN_TX_POLICY_PRIO;
    }
    if (strcmp(s, "prio_abort") == 0) {
        return CAN_TX_POLICY_PRIO_ABORT;
    }
    fprintf(stderr, "Unknown policy '%s', defaulting to prio_abort\n", s);
    return CAN_TX_POLICY_PRIO_ABORT;
}

int main(int argc, char *argv[])
{
    can_tx_policy_t policy = CAN_TX_POLICY_PRIO_ABORT;
    int can_unit = 0;
    int verbosity = 1;
    int opt;

    while ((opt = getopt(argc, argv, "p:u:v")) != -1) {
        switch (opt) {
        case 'p':
            policy = parse_policy(optarg);
            break;
        case 'u':
            can_unit = atoi(optarg);
            break;
        case 'v':
            verbosity++;
            break;
        default:
            fprintf(stderr, "Usage: %s [-p fifo|prio|prio_abort] [-u unit] [-v]\n", argv[0]);
            return EXIT_FAILURE;
        }
    }

    if (ThreadCtl(_NTO_TCTL_IO_PRIV, NULL) == -1) {
        if (ThreadCtl(_NTO_TCTL_IO, NULL) == -1) {
            perror("dev-can-sja1000: ThreadCtl(_NTO_TCTL_IO)");
            return EXIT_FAILURE;
        }
    }

    static qnx_sja_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.verbosity = verbosity;
    g_ctx = &ctx;

    pthread_mutexattr_t mattr;
    int mrc = pthread_mutexattr_init(&mattr);
    if (mrc != 0) {
        fprintf(stderr, "dev-can-sja1000: pthread_mutexattr_init failed: %s\n", strerror(mrc));
        return EXIT_FAILURE;
    }
    mrc = pthread_mutexattr_setprotocol(&mattr, PTHREAD_PRIO_INHERIT);
    if (mrc != 0) {
        fprintf(stderr, "dev-can-sja1000: pthread_mutexattr_setprotocol failed: %s\n", strerror(mrc));
        pthread_mutexattr_destroy(&mattr);
        return EXIT_FAILURE;
    }
    mrc = pthread_mutex_init(&ctx.lock, &mattr);
    pthread_mutexattr_destroy(&mattr);
    if (mrc != 0) {
        fprintf(stderr, "dev-can-sja1000: pthread_mutex_init failed: %s\n", strerror(mrc));
        return EXIT_FAILURE;
    }

    pthread_condattr_t cattr;
    int crc = pthread_condattr_init(&cattr);
    if (crc != 0) {
        fprintf(stderr, "dev-can-sja1000: pthread_condattr_init failed: %s\n", strerror(crc));
        pthread_mutex_destroy(&ctx.lock);
        return EXIT_FAILURE;
    }
    crc = pthread_condattr_setclock(&cattr, CLOCK_MONOTONIC);
    if (crc != 0) {
        fprintf(stderr, "dev-can-sja1000: pthread_condattr_setclock(CLOCK_MONOTONIC) failed: %s\n",
                strerror(crc));
        pthread_condattr_destroy(&cattr);
        pthread_mutex_destroy(&ctx.lock);
        return EXIT_FAILURE;
    }
    crc = pthread_cond_init(&ctx.wd_cond, &cattr);
    pthread_condattr_destroy(&cattr);
    if (crc != 0) {
        fprintf(stderr, "dev-can-sja1000: pthread_cond_init failed: %s\n", strerror(crc));
        pthread_mutex_destroy(&ctx.lock);
        return EXIT_FAILURE;
    }

    if (init_pci_kvaser(&ctx) != 0) {
        return EXIT_FAILURE;
    }

    init_sja1000_pelican(&ctx);
    if (ctx.verbosity >= 2) {
        printf("dev-can-sja1000: SJA1000 MOD=0x%02x SR=0x%02x IER=0x%02x\n",
               qnx_hal_read_reg(&ctx, SJA1000_REG_MOD),
               qnx_hal_read_reg(&ctx, SJA1000_REG_SR),
               qnx_hal_read_reg(&ctx, SJA1000_REG_IER));
        fflush(stdout);
    }

    sja1000_hal_t hal = {
        .user_ctx = &ctx,
        .read_reg = qnx_hal_read_reg,
        .write_reg = qnx_hal_write_reg,
    };

    if (can_tx_core_init(&ctx.core, &hal, policy, ctx.pool_mem, sizeof(ctx.pool_mem)) != CAN_STATUS_OK) {
        fprintf(stderr, "dev-can-sja1000: can_tx_core_init failed\n");
        return EXIT_FAILURE;
    }
    can_tx_register_callback(&ctx.core, qnx_tx_event_cb, &ctx);

    can_drvr_funcs_t drvr_funcs = {
        .transmit = qnx_can_transmit,
        .devctl = qnx_can_devctl,
        .transmit_raw = qnx_can_transmit_raw,
        .receive_raw = qnx_can_receive_raw,
        .event_handler = qnx_can_event_handler,
    };

    if (can_resmgr_init(&drvr_funcs, verbosity) != 0) {
        fprintf(stderr, "dev-can-sja1000: can_resmgr_init failed\n");
        return EXIT_FAILURE;
    }

    CANDEV_INIT tx_init = {
        .devtype = CANDEV_TYPE_TX,
        .can_unit = can_unit,
        .dev_unit = 0,
        .msgq_size = QNX_CAN_MSGQ_SIZE,
        .waitq_size = QNX_CAN_WAITQ_SIZE,
        .mode = CANDEV_MODE_RAW_FRAME,
    };
    if (can_resmgr_init_device(&ctx.tx_dev, &tx_init) != 0 ||
        can_resmgr_create_device(&ctx.tx_dev) != 0) {
        fprintf(stderr, "dev-can-sja1000: failed to create TX device\n");
        return EXIT_FAILURE;
    }

    CANDEV_INIT rx_init = {
        .devtype = CANDEV_TYPE_RX,
        .can_unit = can_unit,
        .dev_unit = 0,
        .msgq_size = QNX_CAN_MSGQ_SIZE,
        .waitq_size = QNX_CAN_WAITQ_SIZE,
        .mode = CANDEV_MODE_RAW_FRAME,
    };
    if (can_resmgr_init_device(&ctx.rx_dev, &rx_init) != 0) {
        if (ctx.verbosity >= 2) {
            fprintf(stderr, "dev-can-sja1000: can_resmgr_init_device(RX) failed (errno=%d: %s)\n",
                    errno, strerror(errno));
        }
    } else if (can_resmgr_create_device(&ctx.rx_dev) != 0) {
        if (ctx.verbosity >= 2) {
            fprintf(stderr, "dev-can-sja1000: can_resmgr_create_device(RX) failed (errno=%d: %s)\n",
                    errno, strerror(errno));
        }
    }

    ctx.intr_id = can_resmgr_attach_intr(&ctx, (int)ctx.irq, SJA1000_INTR_PULSE_CODE);
    if (ctx.intr_id < 0) {
        fprintf(stderr, "dev-can-sja1000: can_resmgr_attach_intr(irq=%d) failed\n", (int)ctx.irq);
        return EXIT_FAILURE;
    }

    ctx.wd_running = true;
    int trc = pthread_create(&ctx.wd_thread, NULL, watchdog_thread_fn, &ctx);
    if (trc != 0) {
        fprintf(stderr, "dev-can-sja1000: failed to start watchdog thread: %s\n", strerror(trc));
        ctx.wd_running = false;
        pthread_cond_destroy(&ctx.wd_cond);
        pthread_mutex_destroy(&ctx.lock);
        can_resmgr_fini();
        return EXIT_FAILURE;
    }

    printf("dev-can-sja1000: started unit=%d policy=%d irq=%d sja_base=0x%" PRIxPTR "\n",
           can_unit, (int)policy, (int)ctx.irq, ctx.sja_base);
    fflush(stdout);

    can_resmgr_start();

    pthread_mutex_lock(&ctx.lock);
    ctx.wd_running = false;
    pthread_cond_signal(&ctx.wd_cond);
    pthread_mutex_unlock(&ctx.lock);
    pthread_join(ctx.wd_thread, NULL);
    pthread_cond_destroy(&ctx.wd_cond);

    can_resmgr_fini();
    return EXIT_SUCCESS;
}
