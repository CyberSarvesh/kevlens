/*
 * Scenario 5: a message-passing chain. A periodic client (prio 30) sends a
 * request to a gateway thread, which forwards it to a worker thread and
 * replies once the worker has replied. All run on CPU 0, together with a
 * prio 20 "hog" that computes for ~4 ms shortly after each request.
 *
 *   -m inherit  (default) channels are created normally: QNX runs a server
 *               thread at the priority of the client it received from, so
 *               the worker handles the request at 30 and the hog waits.
 *   -m fixed    the worker's channel has _NTO_CHF_FIXED_PRIORITY: the worker
 *               keeps its own priority 10, the hog preempts it, and the
 *               prio 30 client waits through two hops for a prio 20 thread.
 *
 * Usage: msg_chain [-m inherit|fixed] [-n frames]
 *
 * SPDX-License-Identifier: MIT
 */
#include <kevlens.h>

#include "../common/periodic.h"

enum { SEC_REQ = 1, SEC_WORK = 2, SEC_HOG = 3 };

#define FRAME_NS 10000000ull

static int coid_gw, coid_worker, chid_gw, chid_worker;
static uint64_t u_gw, u_work, u_hog;
static struct timespec t0;
static unsigned n = 200;
static volatile int done;

static void *gateway(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "gateway");
    pin_to_cpu(0);
    set_fifo_priority(15);
    for (;;) {
        unsigned msg, reply;
        int rcvid = MsgReceive(chid_gw, &msg, sizeof(msg), NULL);
        if (rcvid <= 0) continue;
        do_work(u_gw);
        if (MsgSend(coid_worker, &msg, sizeof(msg), &reply, sizeof(reply)) == -1) reply = 0;
        MsgReply(rcvid, 0, &reply, sizeof(reply));
        if (msg == ~0u) break;
    }
    return NULL;
}

static void *worker(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "worker");
    pin_to_cpu(0);
    set_fifo_priority(10);
    for (;;) {
        unsigned msg;
        int rcvid = MsgReceive(chid_worker, &msg, sizeof(msg), NULL);
        if (rcvid <= 0) continue;
        if (msg != ~0u) {
            kevlens_begin(SEC_WORK, msg);
            do_work(u_work);
            kevlens_end(SEC_WORK, msg);
        }
        MsgReply(rcvid, 0, &msg, sizeof(msg));
        if (msg == ~0u) break;
    }
    return NULL;
}

static void *hog(void *arg)
{
    (void)arg;
    pthread_setname_np(pthread_self(), "hog");
    pin_to_cpu(0);
    set_fifo_priority(20);
    struct timespec next = t0;
    timespec_add_ns(&next, 300000ull);
    for (unsigned k = 0; k < n && !done; k++) {
        timespec_add_ns(&next, FRAME_NS);
        sleep_until(&next);
        kevlens_release(SEC_HOG, k, &next);
        kevlens_begin(SEC_HOG, k);
        do_work(u_hog);
        kevlens_end(SEC_HOG, k);
    }
    return NULL;
}

int main(int argc, char **argv)
{
    int fixed = 0, opt;
    while ((opt = getopt(argc, argv, "m:n:")) != -1) {
        switch (opt) {
        case 'm':
            if (strcmp(optarg, "fixed") == 0) fixed = 1;
            else if (strcmp(optarg, "inherit") != 0) goto usage;
            break;
        case 'n': n = (unsigned)strtoul(optarg, NULL, 10); break;
        default: goto usage;
        }
    }
    pthread_setname_np(pthread_self(), "client");
    pin_to_cpu(0);
    set_fifo_priority(40);
    u_gw = calibrate_units(100);
    u_work = calibrate_units(800);
    u_hog = calibrate_units(4000);
    kevlens_name(SEC_REQ, "ctrl_request");
    kevlens_name(SEC_WORK, "worker_job");
    kevlens_name(SEC_HOG, "hog");

    chid_gw = ChannelCreate(0);
    chid_worker = ChannelCreate(fixed ? _NTO_CHF_FIXED_PRIORITY : 0);
    coid_gw = ConnectAttach(0, 0, chid_gw, _NTO_SIDE_CHANNEL, 0);
    coid_worker = ConnectAttach(0, 0, chid_worker, _NTO_SIDE_CHANNEL, 0);
    if (chid_gw == -1 || chid_worker == -1 || coid_gw == -1 || coid_worker == -1) {
        perror("msg_chain: channel setup");
        return 1;
    }

    clock_gettime(CLOCK_MONOTONIC, &t0);
    timespec_add_ns(&t0, 50000000ull);
    pthread_t tg, tw, th;
    pthread_create(&tw, NULL, worker, NULL);
    pthread_create(&tg, NULL, gateway, NULL);
    pthread_create(&th, NULL, hog, NULL);
    set_fifo_priority(30);
    printf("msg_chain: pid=%d frames=%u worker channel %s\n", getpid(), n,
           fixed ? "_NTO_CHF_FIXED_PRIORITY" : "default (priority inheritance)");
    fflush(stdout);

    struct timespec next = t0;
    for (unsigned i = 0; i < n; i++) {
        timespec_add_ns(&next, FRAME_NS);
        sleep_until(&next);
        kevlens_release(SEC_REQ, i, &next);
        kevlens_begin(SEC_REQ, i);
        unsigned reply;
        if (MsgSend(coid_gw, &i, sizeof(i), &reply, sizeof(reply)) == -1) perror("msg_chain: MsgSend");
        kevlens_end(SEC_REQ, i);
    }
    done = 1;
    unsigned stop = ~0u, reply;
    MsgSend(coid_gw, &stop, sizeof(stop), &reply, sizeof(reply));
    pthread_join(tg, NULL);
    pthread_join(tw, NULL);
    pthread_join(th, NULL);
    return 0;

usage:
    fprintf(stderr, "usage: %s [-m inherit|fixed] [-n frames]\n", argv[0]);
    return 64;
}
