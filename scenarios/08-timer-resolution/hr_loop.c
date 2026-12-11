/*
 * Scenario 8: late timer wake-ups, and the QNX 8.0 fix.
 *
 * By default a QNX timer expires on a clock tick (1 ms), so a thread that
 * asks to wake between two ticks wakes at the next one. This loop is the
 * healthy loop of scenario 1, driven by a periodic timer that delivers a
 * pulse. With -H it first gives the timer a tolerance below one tick
 * (timer_settime() with TIMER_TOLERANCE), which makes it a high-resolution
 * timer. Nothing else differs between the two modes.
 *
 * The tolerance needs the PROCMGR_AID_HIGH_RESOLUTION_TIMER ability (root
 * has it).
 *
 * Usage: hr_loop [-H] [-p period_us] [-u work_units] [-n iterations] [-P priority]
 *
 * SPDX-License-Identifier: MIT
 */
#include <getopt.h>
#include <kevlens.h>
#include <sys/neutrino.h>

#include "../common/periodic.h"

#define SECTION_CTRL_LOOP 1u
#define PULSE_PERIOD      _PULSE_CODE_MINAVAIL

static void die(const char *what)
{
    perror(what);
    exit(1);
}

int main(int argc, char **argv)
{
    unsigned period_us = 2000, iterations = 2000;
    uint64_t units = 4000;
    int prio = 20, high_resolution = 0, opt;

    while ((opt = getopt(argc, argv, "Hp:u:n:P:")) != -1) {
        switch (opt) {
        case 'H': high_resolution = 1; break;
        case 'p': period_us = (unsigned)strtoul(optarg, NULL, 0); break;
        case 'u': units = strtoull(optarg, NULL, 0); break;
        case 'n': iterations = (unsigned)strtoul(optarg, NULL, 0); break;
        case 'P': prio = atoi(optarg); break;
        default:
            fprintf(stderr, "usage: %s [-H] [-p period_us] [-u work_units] [-n iterations] [-P priority]\n",
                    argv[0]);
            return 2;
        }
    }
    if (period_us == 0 || iterations == 0) {
        fprintf(stderr, "period and iterations must be positive\n");
        return 2;
    }
    set_fifo_priority(prio);

    int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    if (chid == -1) die("ChannelCreate");
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) die("ConnectAttach");

    struct sigevent event;
    SIGEV_PULSE_INIT(&event, coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_PERIOD, 0);
    timer_t timer;
    if (timer_create(CLOCK_MONOTONIC, &event, &timer) == -1) die("timer_create");

    /* Only an inactive timer takes a tolerance, so set it before arming. */
    if (high_resolution) {
        struct itimerspec tolerance = { .it_value = { .tv_nsec = 1 } };
        if (timer_settime(timer, TIMER_TOLERANCE, &tolerance, NULL) == -1) {
            die("timer_settime(TIMER_TOLERANCE)");
        }
    }

    kevlens_name(SECTION_CTRL_LOOP, "ctrl_loop");
    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    timespec_add_ns(&next, 10ull * period_us * 1000u); /* settle before the first period */

    struct itimerspec spec = { .it_value = next };
    timespec_add_ns(&spec.it_interval, (uint64_t)period_us * 1000u);
    if (timer_settime(timer, TIMER_ABSTIME, &spec, NULL) == -1) die("timer_settime");

    for (uint32_t i = 0; i < iterations; i++) {
        struct _pulse pulse;
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) die("MsgReceivePulse");
        kevlens_release(SECTION_CTRL_LOOP, i, &next);
        kevlens_begin(SECTION_CTRL_LOOP, i);
        do_work(units);
        kevlens_end(SECTION_CTRL_LOOP, i);
        timespec_add_ns(&next, (uint64_t)period_us * 1000u);
    }

    printf("hr_loop: pid=%d timer=%s iterations=%u period_us=%u units=%llu prio=%d\n", getpid(),
           high_resolution ? "high-resolution" : "tick", iterations, period_us,
           (unsigned long long)units, prio);
    return 0;
}
