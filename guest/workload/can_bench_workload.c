/**
 * @file can_bench_workload.c
 * @brief Synthetic CAN workload generator running inside QNX 8.0 guest.
 *
 * Submits a deterministic burst of low-priority frames followed by a
 * high-priority urgent frame to /dev/can0/tx0 via CAN_DEVCTL_WRITE_CANMSG_EXT,
 * then reads back driver statistics via CAN_DEVCTL_GET_STATS.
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

int main(int argc, char *argv[])
{
    const char *dev_path = "/dev/can0/tx0";
    unsigned low_burst = 6u;
    int opt;

    while ((opt = getopt(argc, argv, "d:n:")) != -1) {
        switch (opt) {
        case 'd':
            dev_path = optarg;
            break;
        case 'n':
            low_burst = (unsigned)atoi(optarg);
            break;
        default:
            fprintf(stderr, "Usage: %s [-d /dev/can0/tx0] [-n low_burst_count]\n", argv[0]);
            return EXIT_FAILURE;
        }
    }

    int fd = open(dev_path, O_RDWR);
    if (fd < 0) {
        perror("can-bench-workload: open");
        return EXIT_FAILURE;
    }

    uint64_t t_start = now_us();
    for (unsigned i = 0; i < low_burst; i++) {
        uint32_t low_id = 0x400u + i;
        if (send_frame(fd, low_id, 8u, (uint8_t)i) != 0) {
            close(fd);
            return EXIT_FAILURE;
        }
        printf("{\"ev\":\"submit\",\"id\":%u,\"t_us\":%" PRIu64 "}\n", low_id, now_us());
    }

    /* High-priority urgent frame to test preemption / priority inversion */
    if (send_frame(fd, 0x050u, 8u, 0xAAu) != 0) {
        close(fd);
        return EXIT_FAILURE;
    }
    printf("{\"ev\":\"submit_urgent\",\"id\":%u,\"t_us\":%" PRIu64 "}\n", 0x050u, now_us());

    usleep(50000);

    CAN_DEVCTL_STATS stats;
    memset(&stats, 0, sizeof(stats));
    int rc = devctl(fd, CAN_DEVCTL_GET_STATS, &stats, sizeof(stats), NULL);
    if (rc == EOK) {
        printf("{\"ev\":\"summary\",\"elapsed_us\":%" PRIu64 ",\"tx_frames\":%u,\"tx_irqs\":%u}\n",
               now_us() - t_start, stats.transmitted_frames, stats.tx_interrupts);
    }

    close(fd);
    return EXIT_SUCCESS;
}
