/*
 * Scenario 4: priority inversion on a mutex, with and without inheritance.
 *
 * Three SCHED_FIFO threads share CPU 0 and a 10 ms frame:
 *
 *   low  (prio 10)  at  0.0 ms: locks the mutex, computes ~3 ms, unlocks.
 *   high (prio 30)  at  1.0 ms: needs the same mutex for ~0.2 ms.
 *                               Contract: done within 2 ms of its release.
 *   med  (prio 20)  at  1.5 ms: computes ~5 ms, never touches the mutex.
 *
 * With -m none (PTHREAD_PRIO_NONE) high blocks on the mutex, med preempts
 * low, and high waits for all of med's work: unbounded priority inversion.
 * With -m inherit (PTHREAD_PRIO_INHERIT, the QNX default) the kernel raises
 * low to high's priority while high waits, so med cannot preempt it.
 *
 * Usage: prio_inversion [-m none|inherit] [-n frames]
 *
 * SPDX-License-Identifier: MIT
 */
#include <kevlens.h>

#include "../common/periodic.h"

enum { SEC_HIGH = 1, SEC_MED = 2, SEC_LOW = 3 };

#define FRAME_NS   10000000ull
#define HIGH_AT_NS  1000000ull
#define MED_AT_NS   1500000ull

static pthread_mutex_t lock;
static struct timespec t0;      /* start of frame 0 */
static unsigned frames = 200;
static uint64_t u_low, u_high, u_med;

static struct timespec frame_time(unsigned k, uint64_t offset_ns)
{
    struct timespec t = t0;
    timespec_add_ns(&t, k * FRAME_NS + offset_ns);
    return t;
}

static void *low_thread(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "low");
    pin_to_cpu(0);
    set_fifo_priority(10);
    for (unsigned k = 0; k < frames; k++) {
        struct timespec rel = frame_time(k, 0);
        sleep_until(&rel);
        kevlens_release(SEC_LOW, k, &rel);
        kevlens_begin(SEC_LOW, k);
        pthread_mutex_lock(&lock);
        do_work(u_low);
        pthread_mutex_unlock(&lock);
        kevlens_end(SEC_LOW, k);
    }
    return NULL;
}

static void *high_thread(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "high");
    pin_to_cpu(0);
    set_fifo_priority(30);
    for (unsigned k = 0; k < frames; k++) {
        struct timespec rel = frame_time(k, HIGH_AT_NS);
        sleep_until(&rel);
        kevlens_release(SEC_HIGH, k, &rel);
        kevlens_begin(SEC_HIGH, k);
        pthread_mutex_lock(&lock);
        do_work(u_high);
        pthread_mutex_unlock(&lock);
        kevlens_end(SEC_HIGH, k);
    }
    return NULL;
}

static void *med_thread(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "med");
    pin_to_cpu(0);
    set_fifo_priority(20);
    for (unsigned k = 0; k < frames; k++) {
        struct timespec rel = frame_time(k, MED_AT_NS);
        sleep_until(&rel);
        kevlens_release(SEC_MED, k, &rel);
        kevlens_begin(SEC_MED, k);
        do_work(u_med);
        kevlens_end(SEC_MED, k);
    }
    return NULL;
}

int main(int argc, char **argv)
{
    int protocol = PTHREAD_PRIO_NONE;
    int opt;
    while ((opt = getopt(argc, argv, "m:n:")) != -1) {
        switch (opt) {
        case 'm':
            if (strcmp(optarg, "none") == 0) protocol = PTHREAD_PRIO_NONE;
            else if (strcmp(optarg, "inherit") == 0) protocol = PTHREAD_PRIO_INHERIT;
            else { fprintf(stderr, "-m must be none or inherit\n"); return 64; }
            break;
        case 'n': frames = (unsigned)strtoul(optarg, NULL, 10); break;
        default:
            fprintf(stderr, "usage: %s [-m none|inherit] [-n frames]\n", argv[0]);
            return 64;
        }
    }

    pin_to_cpu(0);
    set_fifo_priority(40);   /* main sets things up without being preempted */
    u_low = calibrate_units(3000);
    u_high = calibrate_units(200);
    u_med = calibrate_units(5000);

    pthread_mutexattr_t ma;
    pthread_mutexattr_init(&ma);
    int rc = pthread_mutexattr_setprotocol(&ma, protocol);
    if (rc != 0) {
        fprintf(stderr, "pthread_mutexattr_setprotocol: %s\n", strerror(rc));
        return 1;
    }
    pthread_mutex_init(&lock, &ma);

    kevlens_name(SEC_HIGH, "high_ctrl");
    kevlens_name(SEC_MED, "med_hog");
    kevlens_name(SEC_LOW, "low_logger");

    clock_gettime(CLOCK_MONOTONIC, &t0);
    timespec_add_ns(&t0, 50000000ull);   /* start 50 ms from now */

    pthread_t th[3];
    pthread_create(&th[0], NULL, low_thread, NULL);
    pthread_create(&th[1], NULL, high_thread, NULL);
    pthread_create(&th[2], NULL, med_thread, NULL);
    printf("prio_inversion: pid=%d protocol=%s frames=%u units low=%llu high=%llu med=%llu\n",
           getpid(), protocol == PTHREAD_PRIO_NONE ? "none" : "inherit", frames,
           (unsigned long long)u_low, (unsigned long long)u_high, (unsigned long long)u_med);
    fflush(stdout);
    for (int i = 0; i < 3; i++) pthread_join(th[i], NULL);
    return 0;
}
