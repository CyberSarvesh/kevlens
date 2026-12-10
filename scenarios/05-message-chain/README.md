# Scenario 5: message-passing chain

A periodic client (prio 30) sends each request to a gateway thread, which
forwards it to a worker thread (prio 10) over a second channel and replies
when the worker has replied. A prio 20 hog computes for ~4 ms just after
each request. Everything runs on CPU 0.

```sh
msg_chain -m inherit -n 250   # default channels: the worker inherits prio 30
msg_chain -m fixed -n 250     # worker channel has _NTO_CHF_FIXED_PRIORITY
kevlens check run.jsonl -c scenarios/05-message-chain/kevlens.yaml
```

## What the trace shows

With default channels, the kernel runs the gateway and then the worker at
the client's priority 30 as each one receives the message (their `th`
events carry `pr 30`). The hog waits until the request is done.

With `_NTO_CHF_FIXED_PRIORITY` on the worker's channel, the worker becomes
READY at its own priority 10 when the gateway sends. The hog (prio 20) runs
first, so the prio 30 client waits for the hog through two hops.

## What kevlens reports (QEMU x86_64, capture C-006)

| | `ctrl_request` response p50 / max | Inversions over 1 ms | Verdict |
|---|---|---|---|
| `-m inherit` | 1.72 / 5.26 ms | none | **PASS** (exit 0) |
| `-m fixed` | 4.34 / 46.52 ms | yes, worst 42.0 ms | **FAIL** (exit 1) |

The worst `-m fixed` request reads:

> waited 45688 µs for a reply from msg_chain held by msg_chain gateway
> (prio 30), which waited for msg_chain worker (prio 10); along that chain
> they ran 806 µs, were ready but preempted 44882 µs. PRIORITY INVERSION:
> devb-eide eide_driver_thread (prio 21) ran 22531 µs, msg_chain hog
> (prio 20) ran 19269 µs while a prio 30 thread waited.

The disk driver at prio 21 shows up too: a prio 10 worker can be preempted
by any system thread above 10, which is the real hazard of a fixed-priority
server on the request path.

The gateway is reported at prio 30, its priority whenever it is seen in the
trace: it only ever runs on behalf of the client. Its configured priority
(15) never appears in a thread-state event.
