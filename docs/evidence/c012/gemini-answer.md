# kevlens fix

Model: gemini-4-hydrogen (gemini). Evidence: tests/golden/c004-prio-inversion-none.jsonl.gz. Source: scenarios/04-priority-inversion/prio_inversion.c.
The model proposes; the contract decides. Rebuild, rerun and `kevlens check` to find out.

**Diagnosis**

`high_ctrl` (`high`, priority 30) missed its 7000 µs deadline 216 times (worst response 19027 µs) because of unbounded priority inversion on mutex `lock` (`0x13c56c2050`), which was initialized with `PTHREAD_PRIO_NONE`. When `low` (priority 10) holds `lock` and `high` blocks on it, `low` stays at priority 10 and is preempted for up to 16486 µs by medium-priority threads such as `med` (priority 20) and system threads like `devb-eide` (priority 21).

Changing the default mutex protocol in `prio_inversion.c` from `PTHREAD_PRIO_NONE` to `PTHREAD_PRIO_INHERIT` enables priority inheritance on `lock`, boosting `low` to priority 30 while `high` is waiting so medium-priority threads cannot preempt it.
