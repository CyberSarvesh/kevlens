/*
 * Scenario 3: preemption by a higher-priority thread. A 500 Hz control loop
 * (prio 30) shares CPU 0 with a "telemetry" thread at prio 40 that wakes
 * every 37 ms and computes for ~1.5 ms. The 37 ms period drifts against the
 * 2 ms loop, so now and then the burst lands on a control period and the
 * loop has to wait for the CPU.
 *
 * The loop runs at 30, not lower: on the QEMU image the disk driver
 * (devb-eide) and network stack (io-sock) have threads at priority 21, and a
 * loop below them is preempted by system I/O as well (TRACE_FINDINGS C-005).
 *
 * Usage: preemption [-n periods] [-B burst_us] [-P burst_period_us]
 *
 * SPDX-License-Identifier: MIT
 */
#include <kevlens.h>

#include "../common/periodic.h"

enum { SEC_CTRL = 1, SEC_BURST = 2 };

static unsigned n = 2500;
static uint64_t u_ctrl, u_burst, burst_period_ns = 37000000ull;
static volatile int done;

static void *burst_thread(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "telemetry");
    pin_to_cpu(0);
    set_fifo_priority(40);
    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    for (unsigned k = 0; !done; k++) {
        timespec_add_ns(&next, burst_period_ns);
        sleep_until(&next);
        kevlens_release(SEC_BURST, k, &next);
        kevlens_begin(SEC_BURST, k);
        do_work(u_burst);
        kevlens_end(SEC_BURST, k);
    }
    return NULL;
}

int main(int argc, char **argv)
{
    double burst_us = 1500;
    int opt;
    while ((opt = getopt(argc, argv, "n:B:P:")) != -1) {
        switch (opt) {
        case 'n': n = (unsigned)strtoul(optarg, NULL, 10); break;
        case 'B': burst_us = atof(optarg); break;
        case 'P': burst_period_ns = (uint64_t)(atof(optarg) * 1000.0); break;
        default:
            fprintf(stderr, "usage: %s [-n periods] [-B burst_us] [-P burst_period_us]\n", argv[0]);
            return 64;
        }
    }
    pthread_setname_np(pthread_self(), "ctrl");
    pin_to_cpu(0);
    set_fifo_priority(50);           /* calibrate undisturbed */
    u_ctrl = calibrate_units(400);
    u_burst = calibrate_units(burst_us);
    kevlens_name(SEC_CTRL, "ctrl_500hz");
    kevlens_name(SEC_BURST, "telemetry_burst");

    pthread_t bt;
    pthread_create(&bt, NULL, burst_thread, NULL);
    set_fifo_priority(30);
    printf("preemption: pid=%d periods=%u burst %.0f us every %.1f ms at prio 40\n",
           getpid(), n, burst_us, (double)burst_period_ns / 1e6);
    fflush(stdout);

    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    timespec_add_ns(&next, 20000000ull);
    for (unsigned i = 0; i < n; i++) {
        timespec_add_ns(&next, 2000000ull);
        sleep_until(&next);
        kevlens_release(SEC_CTRL, i, &next);
        kevlens_begin(SEC_CTRL, i);
        do_work(u_ctrl);
        kevlens_end(SEC_CTRL, i);
    }
    done = 1;
    pthread_join(bt, NULL);
    return 0;
}
