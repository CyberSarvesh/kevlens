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
 *         wait_for_next_period();
 *         kevlens_begin(CTRL_LOOP, i);
 *         do_control_work();
 *         kevlens_end(CTRL_LOOP, i);
 *     }
 *
 * Section ids are small integers you choose (0 .. 2^32-1); kevlens_name()
 * gives an id a human-readable name for reports. The second argument of
 * begin/end is a sequence number that pairs a begin with its end, which keeps
 * the pairing unambiguous when sections overlap across threads.
 *
 * Events only appear in a trace while tracelogger (or kevlens-capture) is
 * logging. If your program names its sections before logging starts, call
 * kevlens_name() again later; the analyser keeps the most recent name.
 *
 * Configuration (define before including):
 *     KEVLENS_DISABLE       every call compiles to nothing
 *     KEVLENS_EVENT_BASE    first of the four user event numbers kevlens
 *                           uses (default 0x3c0). Change it if your program
 *                           already uses user events in 0x3c0..0x3c3. The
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

#if defined(__QNXNTO__) && !defined(KEVLENS_DISABLE)

#include <sys/trace.h>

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

#ifdef __cplusplus
}
#endif

#else /* instrumentation disabled or not building for QNX */

static inline void kevlens_name(uint32_t id, const char *name) { (void)id; (void)name; }
static inline void kevlens_begin(uint32_t id, uint32_t seq) { (void)id; (void)seq; }
static inline void kevlens_end(uint32_t id, uint32_t seq) { (void)id; (void)seq; }
static inline void kevlens_mark(uint32_t id, uint32_t value) { (void)id; (void)value; }

#endif

#endif /* KEVLENS_H */
