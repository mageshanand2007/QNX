/**
 * @file can_bench_workload.c
 * @brief Synthetic CAN workload generator running inside QNX 8.0 guest.
 *
 * Submits a tight burst of low-priority frames followed by a high-priority
 * urgent frame to /dev/can0/tx0 via CAN_DEVCTL_TX_FRAME_RAW without serial
 * console stalls between frames, enabling real SJA1000 CMR.AT preemption
 * under timed virtual-bus contention. With -a (default), runs paired FIFO,
 * PRIO, and PRIO+ABORT phases sequentially via CAN_DEVCTL_SET_PRIO.
 */

#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/can_dcmd.h>
#include <time.h>
#include <unistd.h>

#define MAX_BURST_FRAMES 32u

typedef struct submit_record {
    uint32_t id;
    uint64_t t_us;
    int      is_urgent;
} submit_record_t;

static uint64_t now_us(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0u;
    }
    return ((uint64_t)ts.tv_sec * 1000000ULL) + ((uint64_t)ts.tv_nsec / 1000ULL);
}

static int send_frame(int fd, uint32_t mid, uint8_t dlc, uint8_t tag)
{
    CAN_MSG msg;
    memset(&msg, 0, sizeof(msg));
    msg.mid = mid;
    msg.len = (dlc > 8u) ? 8u : dlc;
    for (uint8_t i = 0; i < msg.len; i++) {
        msg.dat[i] = (uint8_t)(tag + i);
    }
    msg.ext.is_extended_mid = 0u;
    msg.ext.is_remote_frame = 0u;
    msg.ext.timestamp = (uint32_t)now_us();

    int rc = devctl(fd, CAN_DEVCTL_TX_FRAME_RAW, &msg, sizeof(msg), NULL);
    if (rc != EOK) {
        fprintf(stderr, "can-bench-workload: devctl(TX_FRAME_RAW id=0x%x) failed: %s\n",
                mid, strerror(rc));
        return -1;
    }
    return 0;
}

static int run_phase(int fd, const char *policy_name, uint32_t policy_id,
                     unsigned low_burst, unsigned urgent_after)
{
    submit_record_t records[MAX_BURST_FRAMES + 1u];
    unsigned rec_count = 0u;
    int urgent_sent = 0;

    if (policy_id != UINT32_MAX) {
        int prc = devctl(fd, CAN_DEVCTL_SET_PRIO, &policy_id, sizeof(policy_id), NULL);
        if (prc != EOK) {
            fprintf(stderr, "can-bench-workload: devctl(SET_PRIO=%u) failed: %s\n",
                    policy_id, strerror(prc));
            return -1;
        }
    }

    printf("=== PHASE %s ===\n", policy_name);
    fflush(stdout);

    uint64_t t_start = now_us();

    /* Tight submission burst without printf() stalls so SJA1000 TX buffer + bus contend.
     * With -u N the urgent frame is submitted right after the Nth low frame, which
     * targets the abort at a frame still inside its arbitration window (Case A)
     * instead of one already transmitting its data phase (Case B). */
    for (unsigned i = 0; i < low_burst; i++) {
        uint32_t low_id = 0x400u + i;
        if (send_frame(fd, low_id, 8u, (uint8_t)i) != 0) {
            return -1;
        }
        records[rec_count].id = low_id;
        records[rec_count].t_us = now_us();
        records[rec_count].is_urgent = 0;
        rec_count++;

        if (!urgent_sent && (i + 1u) >= urgent_after) {
            if (send_frame(fd, 0x050u, 8u, 0xAAu) != 0) {
                return -1;
            }
            records[rec_count].id = 0x050u;
            records[rec_count].t_us = now_us();
            records[rec_count].is_urgent = 1;
            rec_count++;
            urgent_sent = 1;
        }
    }

    /* Urgent high-priority frame to trigger preemptive CMR.AT abort race */
    if (!urgent_sent) {
        if (send_frame(fd, 0x050u, 8u, 0xAAu) != 0) {
            return -1;
        }
        records[rec_count].id = 0x050u;
        records[rec_count].t_us = now_us();
        records[rec_count].is_urgent = 1;
        rec_count++;
    }

    /* Wait for all timed bus frames + background contention to settle */
    usleep(180000);

    for (unsigned i = 0; i < rec_count; i++) {
        printf("{\"ev\":\"%s\",\"policy\":\"%s\",\"id\":%u,\"t_us\":%" PRIu64 "}\n",
               records[i].is_urgent ? "submit_urgent" : "submit",
               policy_name, records[i].id, records[i].t_us);
    }

    CAN_DEVCTL_STATS stats;
    memset(&stats, 0, sizeof(stats));
    int rc = devctl(fd, CAN_DEVCTL_GET_STATS, &stats, sizeof(stats), NULL);
    if (rc == EOK) {
        printf("{\"ev\":\"summary\",\"policy\":\"%s\",\"elapsed_us\":%" PRIu64
               ",\"tx_frames\":%u,\"tx_irqs\":%u}\n",
               policy_name, now_us() - t_start,
               stats.transmitted_frames, stats.tx_interrupts);
    }
    fflush(stdout);
    return 0;
}

int main(int argc, char *argv[])
{
    const char *dev_path = "/dev/can0/tx0";
    unsigned low_burst = 6u;
    unsigned urgent_after = 0u;   /* 0 = after the whole burst */
    int race_only = 0;            /* -r: one PRIO_ABORT phase with early urgent */
    int paired_all = 0;
    int opt;

    while ((opt = getopt(argc, argv, "ad:n:u:r")) != -1) {
        switch (opt) {
        case 'a':
            paired_all = 1;
            break;
        case 'r':
            race_only = 1;
            break;
        case 'd':
            dev_path = optarg;
            break;
        case 'n':
            low_burst = (unsigned)atoi(optarg);
            if (low_burst > MAX_BURST_FRAMES) {
                low_burst = MAX_BURST_FRAMES;
            }
            break;
        case 'u':
            urgent_after = (unsigned)atoi(optarg);
            break;
        default:
            fprintf(stderr, "Usage: %s [-a] [-d /dev/can0/tx0] [-n low_burst_count] [-u urgent_after]\n", argv[0]);
            return EXIT_FAILURE;
        }
    }
    if (urgent_after == 0u || urgent_after > low_burst) {
        urgent_after = low_burst;
    }

    int fd = open(dev_path, O_RDWR);
    if (fd < 0) {
        perror("can-bench-workload: open");
        return EXIT_FAILURE;
    }

    int rc = 0;
    if (paired_all) {
        rc |= run_phase(fd, "FIFO", 0u, low_burst, urgent_after);
        rc |= run_phase(fd, "PRIO", 1u, low_burst, urgent_after);
        rc |= run_phase(fd, "PRIO_ABORT", 2u, low_burst, urgent_after);
    } else if (race_only) {
        /* One PRIO_ABORT phase with the urgent frame submitted while the first
         * low-priority frame is still contending for the bus (fresh bg burst).
         * Named separately so its counters stay distinguishable from the
         * paired PRIO_ABORT phase. */
        rc |= run_phase(fd, "ABORT_RACE", 2u, low_burst, urgent_after ? urgent_after : 1u);
    } else {
        rc |= run_phase(fd, "ACTIVE", UINT32_MAX, low_burst, urgent_after);
    }

    close(fd);
    return (rc == 0) ? EXIT_SUCCESS : EXIT_FAILURE;
}
