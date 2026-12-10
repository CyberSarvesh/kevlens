/*
 * Scenario 1: a healthy periodic control loop.
 *
 * A SCHED_FIFO thread wakes every period with clock_nanosleep(TIMER_ABSTIME),
 * does a fixed amount of work and marks each execution with kevlens_begin()
 * and kevlens_end(). Nothing interferes with it, so every execution should
 * finish well inside its deadline. This is the baseline that must pass.
 *
 * The program also measures itself with ClockCycles() and prints a summary,
 * so the analyser's numbers can be checked against an independent source.
 *
 * Usage: healthy_loop [-p period_us] [-w work_us] [-n iterations] [-P priority]
 *
 * SPDX-License-Identifier: MIT
 */
#include <getopt.h>
#include <kevlens.h>

#include "../common/periodic.h"

#define SECTION_CTRL_LOOP 1u

int main(int argc, char **argv)
{
    unsigned period_us = 2000, work_us = 300, iterations = 2000;
    uint64_t fixed_units = 0;
    int prio = 20, opt;

    while ((opt = getopt(argc, argv, "p:w:n:P:u:")) != -1) {
        switch (opt) {
        case 'p': period_us = (unsigned)strtoul(optarg, NULL, 0); break;
        case 'w': work_us = (unsigned)strtoul(optarg, NULL, 0); break;
        case 'n': iterations = (unsigned)strtoul(optarg, NULL, 0); break;
        case 'P': prio = atoi(optarg); break;
        /* -u: a fixed amount of work instead of -w's calibration, which
         * varies by several percent from run to run. Regression comparisons
         * need the same work in both runs. */
        case 'u': fixed_units = strtoull(optarg, NULL, 0); break;
        default:
            fprintf(stderr, "usage: %s [-p period_us] [-w work_us | -u units] [-n iterations] [-P priority]\n",
                    argv[0]);
            return 2;
        }
    }
    if (period_us == 0 || work_us >= period_us || iterations == 0) {
        fprintf(stderr, "need 0 < work_us < period_us and iterations > 0\n");
        return 2;
    }

    set_fifo_priority(prio);
    uint64_t units = fixed_units ? fixed_units : calibrate_units(work_us);
    kevlens_name(SECTION_CTRL_LOOP, "ctrl_loop");

    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    timespec_add_ns(&next, 10ull * period_us * 1000u); /* settle before the first period */

    uint64_t max_resp = 0, sum_resp = 0;
    for (uint32_t i = 0; i < iterations; i++) {
        timespec_add_ns(&next, (uint64_t)period_us * 1000u);
        int rc;
        while ((rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL)) == EINTR) {
        }
        if (rc != 0) {
            fprintf(stderr, "clock_nanosleep: %s\n", strerror(rc));
            return 1;
        }
        kevlens_release(SECTION_CTRL_LOOP, i, &next);
        uint64_t t0 = ClockCycles();
        kevlens_begin(SECTION_CTRL_LOOP, i);
        do_work(units);
        kevlens_end(SECTION_CTRL_LOOP, i);
        uint64_t d = ClockCycles() - t0;
        sum_resp += d;
        if (d > max_resp) max_resp = d;
    }

    printf("healthy_loop: pid=%d iterations=%u period_us=%u work_us=%u prio=%d units=%llu\n",
           getpid(), iterations, period_us, work_us, prio, (unsigned long long)units);
    printf("healthy_loop: self-measured execution mean=%.1fus max=%.1fus\n",
           cycles_to_us(sum_resp / iterations), cycles_to_us(max_resp));
    return 0;
}
