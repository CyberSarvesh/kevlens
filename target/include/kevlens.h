/*
 * kevlens.h - timing instrumentation for QNX 8.0 programs.
 *
 * Header-only. Marks timing-critical sections so kevlens can check them
 * against timing contracts. Each call inserts one QNX user trace event
 * (class _NTO_TRACE_USER) through the libc trace_logi()/trace_logf()
 * functions, so the marks land in the same .kev file as the kernel's own
 * scheduling, message-passing and synchronisation events.
 *
 * Usage:
 *     #include <kevlens.h>
 *
 *     #define CTRL_LOOP 1
 *     kevlens_name(CTRL_LOOP, "ctrl_loop");      // once, after tracing starts
 *     for (uint32_t i = 0;; i++) {
 *         clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
 *         kevlens_release(CTRL_LOOP, i, &next);  // optional, see below
 *         kevlens_begin(CTRL_LOOP, i);
 *         do_control_work();
 *         kevlens_end(CTRL_LOOP, i);
 *     }
 *
 * Section ids are small integers you choose (0 .. 1023 if you use
 * kevlens_release()); kevlens_name() gives an id a human-readable name for
 * reports. The second argument of begin/end is a sequence number that pairs a
 * begin with its end. If several threads run the same section id, their
 * sequence numbers must not collide (or give each thread its own id).
 *
 * kevlens_release() records when execution `seq` was *meant* to start (a
 * CLOCK_MONOTONIC time, usually the absolute wake-up time you slept until).
 * Without it the analyser has to infer releases from a fixed-period grid,
 * and timer granularity or a step between the timer clock and the CPU cycle
 * counter can make that inference wrong. With it, start latency and response
 * time are measured from the true release. It logs how late the caller is
 * at the moment of the call, measured on CLOCK_MONOTONIC, so the analyser can
 * place the release exactly on the trace's own time axis. Lateness is clamped
 * to +-2.147 s.
 *
 * Events only appear in a trace while tracelogger (or kevlens-capture) is
 * logging. If your program names its sections before logging starts, call
 * kevlens_name() again later; the analyser keeps the most recent name.
 *
 * Configuration (define before including):
 *     KEVLENS_DISABLE       every call compiles to nothing
 *     KEVLENS_EVENT_BASE    first of the five user event numbers kevlens
 *                           uses (default 0x3c0). Change it if your program
 *                           already uses user events in 0x3c0..0x3c4. The
 *                           exporter must be told the same base (-b option).
 *
 * On anything that is not QNX the calls also compile to nothing, so the
 * same source builds unchanged for host unit tests.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef KEVLENS_H
#define KEVLENS_H

#include <stdint.h>

#ifndef KEVLENS_EVENT_BASE
#define KEVLENS_EVENT_BASE 0x3c0u
#endif

/* Event numbers within the _NTO_TRACE_USER class. The payload layout of each
 * is part of the kevlens event schema (docs/EVENT_SCHEMA.md); do not change
 * it without bumping the schema version. */
#define KEVLENS_EV_NAME  (KEVLENS_EVENT_BASE + 0u) /* string: "<id> <name>"    */
#define KEVLENS_EV_BEGIN (KEVLENS_EVENT_BASE + 1u) /* ints:   id, sequence      */
#define KEVLENS_EV_END   (KEVLENS_EVENT_BASE + 2u) /* ints:   id, sequence      */
#define KEVLENS_EV_MARK  (KEVLENS_EVENT_BASE + 3u) /* ints:   id, value         */
#define KEVLENS_EV_RELEASE (KEVLENS_EVENT_BASE + 4u) /* ints: id<<22 | seq&0x3fffff,
                                                       lateness ns (signed) */

/* kevlens_release() packs id and sequence into one word: ids up to 1023,
 * sequence numbers compared modulo 2^22. A larger id records no release: it
 * would be read back as another section's. */
#define KEVLENS_RELEASE_SEQ_BITS 22u
#define KEVLENS_RELEASE_SEQ_MASK ((1u << KEVLENS_RELEASE_SEQ_BITS) - 1u)

#if defined(__QNXNTO__) && !defined(KEVLENS_DISABLE)

#include <sys/trace.h>
#include <time.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Give section `id` a name shown in reports. Names longer than 63
 * characters are truncated. */
static inline void kevlens_name(uint32_t id, const char *name)
{
    (void)trace_nlogf((int)KEVLENS_EV_NAME, 80, "%u %.63s", (unsigned)id, name);
}

/* Start of one execution of section `id`. */
static inline void kevlens_begin(uint32_t id, uint32_t seq)
{
    (void)trace_logi((int)KEVLENS_EV_BEGIN, id, seq);
}

/* End of the execution of section `id` started with the same `seq`. */
static inline void kevlens_end(uint32_t id, uint32_t seq)
{
    (void)trace_logi((int)KEVLENS_EV_END, id, seq);
}

/* A point event: something happened in section `id`, with a value. */
static inline void kevlens_mark(uint32_t id, uint32_t value)
{
    (void)trace_logi((int)KEVLENS_EV_MARK, id, value);
}

/* Execution `seq` of section `id` was released at `release` (CLOCK_MONOTONIC).
 * Call it after waking up, before kevlens_begin(). */
static inline void kevlens_release(uint32_t id, uint32_t seq, const struct timespec *release)
{
    struct timespec now;
    if (id >= (1u << (32u - KEVLENS_RELEASE_SEQ_BITS))
        || clock_gettime(CLOCK_MONOTONIC, &now) != 0) {
        return;
    }
    int64_t late = (int64_t)(now.tv_sec - release->tv_sec) * 1000000000LL
                 + (int64_t)(now.tv_nsec - release->tv_nsec);
    if (late > INT32_MAX) {
        late = INT32_MAX;
    } else if (late < INT32_MIN) {
        late = INT32_MIN;
    }
    (void)trace_logi((int)KEVLENS_EV_RELEASE,
                     (id << KEVLENS_RELEASE_SEQ_BITS) | (seq & KEVLENS_RELEASE_SEQ_MASK),
                     (unsigned)(int32_t)late);
}

#ifdef __cplusplus
}
#endif

#else /* instrumentation disabled or not building for QNX */

static inline void kevlens_name(uint32_t id, const char *name) { (void)id; (void)name; }
static inline void kevlens_begin(uint32_t id, uint32_t seq) { (void)id; (void)seq; }
static inline void kevlens_end(uint32_t id, uint32_t seq) { (void)id; (void)seq; }
static inline void kevlens_mark(uint32_t id, uint32_t value) { (void)id; (void)value; }
struct timespec;
static inline void kevlens_release(uint32_t id, uint32_t seq, const struct timespec *release)
{
    (void)id; (void)seq; (void)release;
}

#endif

#endif /* KEVLENS_H */
