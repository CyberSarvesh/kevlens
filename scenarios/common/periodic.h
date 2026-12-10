/*
 * Shared helpers for kevlens scenario programs (QNX 8.0).
 *
 * A periodic task here does a *fixed amount of computation* per period, not a
 * fixed wall-clock busy-wait. If something preempts it, the work takes longer
 * in wall-clock time, which is exactly the effect the scenarios need to show.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef KEVLENS_SCENARIO_PERIODIC_H
#define KEVLENS_SCENARIO_PERIODIC_H

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>

static inline uint64_t cycles_per_sec(void)
{
    return SYSPAGE_ENTRY(qtime)->cycles_per_sec;
}

static inline double cycles_to_us(uint64_t c)
{
    return (double)c * 1e6 / (double)cycles_per_sec();
}

/* One unit of work: a short dependent arithmetic chain the compiler cannot
 * remove. */
static inline uint32_t work_unit(uint32_t x)
{
    for (int i = 0; i < 64; i++) {
        x = x * 1664525u + 1013904223u;
    }
    return x;
}

static volatile uint32_t work_sink;

static inline void do_work(uint64_t units)
{
    uint32_t x = work_sink;
    for (uint64_t i = 0; i < units; i++) {
        x = work_unit(x);
    }
    work_sink = x;
}

/* How many work units take `us` microseconds on an idle CPU. Takes the
 * fastest of several trials so a stray interrupt does not inflate it. */
static inline uint64_t calibrate_units(double us)
{
    const uint64_t probe = 20000;
    uint64_t best = UINT64_MAX;
    for (int t = 0; t < 7; t++) {
        uint64_t a = ClockCycles();
        do_work(probe);
        uint64_t d = ClockCycles() - a;
        if (d < best) best = d;
    }
    double us_per_unit = cycles_to_us(best) / (double)probe;
    uint64_t units = (uint64_t)(us / us_per_unit);
    return units ? units : 1;
}

/* Switch the calling thread to SCHED_FIFO at `prio`. Exits with a clear
 * message if that is not allowed. */
static inline void set_fifo_priority(int prio)
{
    struct sched_param sp = { .sched_priority = prio };
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    if (rc != 0) {
        fprintf(stderr, "cannot set SCHED_FIFO priority %d: %s\n"
                        "  (run as root, or give the process the priority ability)\n",
                prio, strerror(rc));
        exit(2);
    }
}

/* Restrict the calling thread to one CPU, so threads of a scenario compete
 * for the same processor. Exits with a message on failure. */
static inline void pin_to_cpu(unsigned cpu)
{
    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)(1u << cpu)) == -1) {
        fprintf(stderr, "cannot pin thread to CPU %u: %s\n", cpu, strerror(errno));
        exit(2);
    }
}

/* Sleep until absolute CLOCK_MONOTONIC time `t`, retrying on signals. */
static inline void sleep_until(const struct timespec *t)
{
    int rc;
    while ((rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, t, NULL)) == EINTR) {
    }
    if (rc != 0) {
        fprintf(stderr, "clock_nanosleep: %s\n", strerror(rc));
        exit(1);
    }
}

static inline void timespec_add_ns(struct timespec *t, uint64_t ns)
{
    t->tv_nsec += (long)(ns % 1000000000u);
    t->tv_sec += (time_t)(ns / 1000000000u);
    if (t->tv_nsec >= 1000000000L) {
        t->tv_nsec -= 1000000000L;
        t->tv_sec += 1;
    }
}

#endif
