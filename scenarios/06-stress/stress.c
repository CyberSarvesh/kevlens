/*
 * Scenario 6: a control loop under system load. A 500 Hz loop (~300 us of
 * work) runs while the machine is kept busy at lower priorities:
 *
 *   one CPU hog per CPU   prio 9, pinned, 4 ms busy / 1 ms asleep
 *   file I/O              prio 12, writes and reads 256 KiB in /dev/shmem
 *   message ping-pong     prio 15, two threads sending to each other
 *
 * File I/O (2 write/read cycles) and ping-pong (10 round trips) sleep 1 ms
 * after each burst. At its
 * default priority (40) the loop is above all of it and the load should not
 * change its timing. With -P below 9 it competes with the hogs and kevlens
 * names them.
 *
 * The hogs stay below 10, where system services such as sshd run, and all
 * load stops at a fixed time even if the loop never gets the CPU: a first
 * version with prio 10 hogs and no stop time made the target unreachable
 * when the loop ran at 8.
 *
 * Usage: stress [-P loop_prio] [-n periods]
 *
 * SPDX-License-Identifier: MIT
 */
#include <fcntl.h>
#include <kevlens.h>

#include "../common/periodic.h"

enum { SEC_CTRL = 1 };

static volatile int done;
static int chid, coid;
static struct timespec stop_at;    /* all load ends here, whatever the loop does */

static int ts_before(const struct timespec *a, const struct timespec *b)
{
    return a->tv_sec < b->tv_sec || (a->tv_sec == b->tv_sec && a->tv_nsec < b->tv_nsec);
}

static int load_over(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return done || !ts_before(&now, &stop_at);
}

static uint64_t u_hog;             /* work units for ~4 ms */

static void sleep_1ms(void)
{
    struct timespec ms = {0, 1000000};
    nanosleep(&ms, NULL);
}

/* The load is throttled by count, not by reading the clock in a tight loop:
 * every kernel call is a trace event, and an unthrottled ping-pong filled a
 * 262 MB trace in 5 s. */
static void *cpu_hog(void *arg)
{
    unsigned cpu = (unsigned)(uintptr_t)arg;
    char name[16];
    snprintf(name, sizeof(name), "hog_cpu%u", cpu);
    pthread_setname_np(pthread_self(), name);
    pin_to_cpu(cpu);
    set_fifo_priority(9);
    while (!load_over()) {
        do_work(u_hog);
        sleep_1ms();
    }
    return NULL;
}

static void *file_io(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "file_io");
    set_fifo_priority(12);
    static char buf[256 * 1024];
    char path[64];
    snprintf(path, sizeof(path), "/dev/shmem/kevlens-stress-%d", getpid());
    while (!load_over()) {
        for (int k = 0; k < 2; k++) {
            int fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
            if (fd < 0) goto out;
            memset(buf, k, sizeof(buf));
            if (write(fd, buf, sizeof(buf)) < 0) { close(fd); goto out; }
            lseek(fd, 0, SEEK_SET);
            if (read(fd, buf, sizeof(buf)) < 0) { close(fd); goto out; }
            close(fd);
        }
        sleep_1ms();
    }
out:
    unlink(path);
    return NULL;
}

static void *pong(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "pong");
    set_fifo_priority(15);
    for (;;) {
        unsigned msg;
        int rcvid = MsgReceive(chid, &msg, sizeof(msg), NULL);
        if (rcvid <= 0) continue;
        MsgReply(rcvid, 0, &msg, sizeof(msg));
        if (msg == ~0u) break;
    }
    return NULL;
}

static void *ping(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "ping");
    set_fifo_priority(15);
    unsigned msg = 0, reply;
    while (!load_over()) {
        for (int k = 0; k < 10; k++) {
            MsgSend(coid, &msg, sizeof(msg), &reply, sizeof(reply));
            msg = (msg + 1) & 0x7fffffff;
        }
        sleep_1ms();
    }
    msg = ~0u;
    MsgSend(coid, &msg, sizeof(msg), &reply, sizeof(reply));
    return NULL;
}

int main(int argc, char **argv)
{
    int loop_prio = 40, opt;
    unsigned n = 2500;
    while ((opt = getopt(argc, argv, "P:n:")) != -1) {
        switch (opt) {
        case 'P': loop_prio = atoi(optarg); break;
        case 'n': n = (unsigned)strtoul(optarg, NULL, 10); break;
        default:
            fprintf(stderr, "usage: %s [-P loop_prio] [-n periods]\n", argv[0]);
            return 64;
        }
    }
    pthread_setname_np(pthread_self(), "ctrl");
    set_fifo_priority(50);
    uint64_t u = calibrate_units(300);
    u_hog = calibrate_units(4000);
    kevlens_name(SEC_CTRL, "ctrl_loop");
    chid = ChannelCreate(0);
    coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (chid == -1 || coid == -1) {
        perror("stress: channel setup");
        return 1;
    }

    clock_gettime(CLOCK_MONOTONIC, &stop_at);
    timespec_add_ns(&stop_at, 50000000ull + (uint64_t)n * 2000000ull + 100000000ull);
    unsigned ncpu = _syspage_ptr->num_cpu;
    pthread_t t[16];
    unsigned nt = 0;
    for (unsigned c = 0; c < ncpu && nt < 12; c++) pthread_create(&t[nt++], NULL, cpu_hog, (void *)(uintptr_t)c);
    pthread_create(&t[nt++], NULL, file_io, NULL);
    pthread_create(&t[nt++], NULL, pong, NULL);
    pthread_create(&t[nt++], NULL, ping, NULL);
    set_fifo_priority(loop_prio);
    printf("stress: pid=%d periods=%u loop prio %d, load: %u CPU hogs (9), file I/O (12), ping-pong (15)\n",
           getpid(), n, loop_prio, ncpu);
    fflush(stdout);

    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    timespec_add_ns(&next, 50000000ull);
    for (unsigned i = 0; i < n; i++) {
        timespec_add_ns(&next, 2000000ull);
        sleep_until(&next);
        kevlens_release(SEC_CTRL, i, &next);
        kevlens_begin(SEC_CTRL, i);
        do_work(u);
        kevlens_end(SEC_CTRL, i);
    }
    set_fifo_priority(50);
    done = 1;
    for (unsigned i = 0; i < nt; i++) pthread_join(t[i], NULL);
    return 0;
}
