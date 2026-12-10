/*
 * Scenario 2: overload. A 500 Hz control loop (prio 30) normally needs
 * ~300 us, but every Nth period it also processes a batch that takes
 * ~2.5 ms, longer than the period. The loop never yields to anyone; it simply has too much
 * to do, so the misses are caused by its own execution time.
 *
 * Usage: overload [-n periods] [-b batch_every] [-w work_us] [-W batch_us]
 *
 * SPDX-License-Identifier: MIT
 */
#include <kevlens.h>

#include "../common/periodic.h"

enum { SEC_CTRL = 1, SEC_BATCH = 2 };

int main(int argc, char **argv)
{
    unsigned n = 2500, batch_every = 50;
    double work_us = 300, batch_us = 2500;
    int opt;
    while ((opt = getopt(argc, argv, "n:b:w:W:")) != -1) {
        switch (opt) {
        case 'n': n = (unsigned)strtoul(optarg, NULL, 10); break;
        case 'b': batch_every = (unsigned)strtoul(optarg, NULL, 10); break;
        case 'w': work_us = atof(optarg); break;
        case 'W': batch_us = atof(optarg); break;
        default:
            fprintf(stderr, "usage: %s [-n periods] [-b batch_every] [-w work_us] [-W batch_us]\n", argv[0]);
            return 64;
        }
    }
    if (batch_every == 0) batch_every = 1;
    pthread_setname_np(pthread_self(), "ctrl");
    pin_to_cpu(0);
    set_fifo_priority(30);
    uint64_t u_work = calibrate_units(work_us), u_batch = calibrate_units(batch_us);
    kevlens_name(SEC_CTRL, "ctrl_loop");
    kevlens_name(SEC_BATCH, "batch");
    printf("overload: pid=%d periods=%u batch every %u (work %.0f us, batch %.0f us)\n",
           getpid(), n, batch_every, work_us, batch_us);
    fflush(stdout);

    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    timespec_add_ns(&next, 20000000ull);
    for (unsigned i = 0; i < n; i++) {
        timespec_add_ns(&next, 2000000ull);
        sleep_until(&next);
        kevlens_release(SEC_CTRL, i, &next);
        kevlens_begin(SEC_CTRL, i);
        do_work(u_work);
        if (i % batch_every == batch_every - 1) {
            kevlens_begin(SEC_BATCH, i);
            do_work(u_batch);
            kevlens_end(SEC_BATCH, i);
        }
        kevlens_end(SEC_CTRL, i);
    }
    return 0;
}
