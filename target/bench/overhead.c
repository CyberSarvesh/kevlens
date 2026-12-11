/* What do the kevlens.h calls cost?
 *
 *   overhead [-n calls-per-batch] [-r batches]
 *
 * "Warm": times batches of kevlens_begin()+kevlens_end() pairs and of
 * kevlens_release() in a tight loop with ClockCycles(), and prints the
 * median, minimum and maximum cost per call over the batches. "Cold": times
 * one begin+end pair straight after a 2 ms sleep, as a periodic loop does,
 * COLD_SAMPLES times (median, p99, max). Each cold sample includes the two
 * ClockCycles() reads. The same source built with
 * -DKEVLENS_DISABLE is the baseline (the calls compile to nothing, so it
 * measures the loop itself). Run the instrumented build with and without a
 * tracelogger running to separate the cost of the call from the cost of
 * recording the event. tools/overhead.sh does all three.
 */
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#include <time.h>
#include <unistd.h>

#include <kevlens.h>

#define MAX_BATCHES 1000
#define COLD_SAMPLES 500

/* Keeps the compiler from deleting or merging loop iterations. */
#define BARRIER() __asm__ volatile("" ::: "memory")

static int cmp_double(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return x < y ? -1 : x > y;
}

static void report(const char *what, double *ns, unsigned r)
{
    qsort(ns, r, sizeof *ns, cmp_double);
    printf("%s median_ns=%.0f min_ns=%.0f max_ns=%.0f\n", what, ns[r / 2], ns[0], ns[r - 1]);
}

/* Time for tracelogger to drain the kernel's buffers between batches. */
static void pause_ms(long ms)
{
    struct timespec t = { 0, ms * 1000000L };
    while (nanosleep(&t, &t) != 0 && errno == EINTR) {
    }
}

int main(int argc, char **argv)
{
    unsigned n = 1000, r = 30;
    int opt;
    while ((opt = getopt(argc, argv, "n:r:")) != -1) {
        if (opt == 'n') {
            n = (unsigned)strtoul(optarg, NULL, 10);
        } else if (opt == 'r') {
            r = (unsigned)strtoul(optarg, NULL, 10);
        } else {
            fprintf(stderr, "usage: %s [-n calls] [-r batches]\n", argv[0]);
            return 64;
        }
    }
    if (n == 0 || r == 0 || r > MAX_BATCHES) {
        fprintf(stderr, "%s: -n must be positive, -r 1..%d\n", argv[0], MAX_BATCHES);
        return 64;
    }

    static double pair[MAX_BATCHES], rel[MAX_BATCHES];
    const double ns_per_cycle = 1e9 / (double)SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    struct timespec released;
    clock_gettime(CLOCK_MONOTONIC, &released);
    kevlens_name(1, "bench");

    for (unsigned b = 0; b < r; b++) {
        uint64_t t0 = ClockCycles();
        for (unsigned i = 0; i < n; i++) {
            kevlens_begin(1, b * n + i);
            kevlens_end(1, b * n + i);
            BARRIER();
        }
        uint64_t t1 = ClockCycles();
        pair[b] = (double)(t1 - t0) * ns_per_cycle / n;
        pause_ms(10);

        t0 = ClockCycles();
        for (unsigned i = 0; i < n; i++) {
            kevlens_release(1, b * n + i, &released);
            BARRIER();
        }
        t1 = ClockCycles();
        rel[b] = (double)(t1 - t0) * ns_per_cycle / n;
        pause_ms(10);
    }

    static double cold[COLD_SAMPLES];
    for (unsigned i = 0; i < COLD_SAMPLES; i++) {
        pause_ms(2);
        uint64_t t0 = ClockCycles();
        kevlens_begin(1, i);
        kevlens_end(1, i);
        uint64_t t1 = ClockCycles();
        cold[i] = (double)(t1 - t0) * ns_per_cycle;
    }
    qsort(cold, COLD_SAMPLES, sizeof *cold, cmp_double);

    printf("calls_per_batch=%u batches=%u\n", n, r);
    report("begin_end_pair", pair, r);
    report("release", rel, r);
    printf("cold_begin_end_pair samples=%d median_ns=%.0f p99_ns=%.0f max_ns=%.0f\n", COLD_SAMPLES,
           cold[COLD_SAMPLES / 2], cold[COLD_SAMPLES * 99 / 100], cold[COLD_SAMPLES - 1]);
    return 0;
}
