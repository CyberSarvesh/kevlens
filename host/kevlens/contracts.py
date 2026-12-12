"""Timing contracts: a small YAML file kept in the user's repository.

Example (``kevlens.yaml``)::

    version: 1
    sections:
      ctrl_loop:                  # name given with kevlens_name(), or "#<id>"
        period_us: 2000           # activation period; enables release-based checks
        deadline_us: 1000         # finish within this long after each release
        allowed_misses: 0         # how many deadline misses are tolerated
        max_start_latency_us: 300 # release -> begin, worst case
        p99_exec_us: 600          # begin -> end, 99th percentile
        min_executions: 100       # fail if the section barely ran

A top-level ``priority_inversion: {max_us: N}`` fails the run if any thread
waits on a lower-priority holder that is preempted by threads below the
waiter's priority for more than N µs in total.

Limit keys have the form ``<stat>_<metric>_us`` where ``stat`` is one of
``max``, ``p50``, ``p90``, ``p99``, ``p999`` and ``metric`` is one of:

* ``exec``          begin to end of one execution;
* ``start_latency`` release to begin (release jitter);
* ``tick_wait``     release to the clock tick that woke the thread;
* ``after_tick``    that clock tick to begin: start latency without the
                    timer resolution (see ticks.py);
* ``response``      release to end;
* ``period``        begin to the next begin.

Release times come from ``kevlens_release()`` marks when the program logs
them, otherwise from the ``period_us`` grid.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .errors import ContractError

STATS = ("max", "p50", "p90", "p99", "p999")
METRICS = ("exec", "start_latency", "tick_wait", "after_tick", "response", "period")
LIMIT_RE = re.compile(r"^(max|p50|p90|p99|p999)_(exec|start_latency|tick_wait|after_tick|response|period)_us$")
PLAIN_KEYS = {"period_us", "deadline_us", "allowed_misses", "min_executions", "description"}

#: Starter contract written by ``kevlens init``.
STARTER = """\
# kevlens timing contracts. Versioned with your code; checked on every run.
# Docs: https://github.com/CyberSarvesh/kevlens/blob/main/docs/CONTRACTS.md
version: 1
sections:
  ctrl_loop:                    # the name passed to kevlens_name()
    description: 500 Hz control loop
    period_us: 2000             # it is released every 2 ms
    deadline_us: 1000           # each run must finish within 1 ms of its release
    allowed_misses: 0
    max_start_latency_us: 500   # release jitter
    p99_exec_us: 800
    min_executions: 100
"""


@dataclass
class Limit:
    key: str
    stat: str
    metric: str
    value_us: float


@dataclass
class SectionContract:
    name: str
    period_us: float | None = None
    deadline_us: float | None = None
    allowed_misses: int = 0
    min_executions: int = 1
    description: str = ""
    limits: list[Limit] = field(default_factory=list)

    def matches(self, sid: int, sname: str) -> bool:
        return self.name == sname or self.name == f"#{sid}"


@dataclass
class Contracts:
    path: str
    sections: list[SectionContract]
    priority_inversion_max_us: float | None = None

    def for_section(self, sid: int, sname: str) -> SectionContract | None:
        return next((c for c in self.sections if c.matches(sid, sname)), None)


def _num(v, where: str, key: str, integer: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ContractError(f"{where}: {key} must be a number, got {v!r}")
    if not math.isfinite(v):
        raise ContractError(f"{where}: {key} must be a finite number, got {v!r}")
    if v < 0:
        raise ContractError(f"{where}: {key} must not be negative")
    if integer and int(v) != v:
        raise ContractError(f"{where}: {key} must be a whole number")
    return int(v) if integer else float(v)


def parse(data, path: str = "<contracts>") -> Contracts:
    if not isinstance(data, dict):
        raise ContractError(f"{path}: expected a mapping with 'version' and 'sections'")
    if data.get("version") != 1:
        raise ContractError(f"{path}: unsupported or missing 'version' (expected 1)",
                            "add 'version: 1' at the top of the file")
    secs = data.get("sections", {})
    pi = data.get("priority_inversion")
    pi_max = None
    if pi is not None:
        if not isinstance(pi, dict) or set(pi) != {"max_us"}:
            raise ContractError(f"{path}: priority_inversion must be a mapping with max_us",
                                "example: priority_inversion: {max_us: 0}")
        pi_max = _num(pi["max_us"], f"{path}: priority_inversion", "max_us")
    if pi is None and (not isinstance(secs, dict) or not secs):
        raise ContractError(f"{path}: 'sections' must map section names to their limits",
                            "see the example in docs/CONTRACTS.md")
    if not isinstance(secs, dict):
        raise ContractError(f"{path}: 'sections' must map section names to their limits")
    unknown_top = set(data) - {"version", "sections", "priority_inversion"}
    if unknown_top:
        raise ContractError(f"{path}: unknown top-level key(s): {', '.join(sorted(unknown_top))}")

    out = []
    for name, body in secs.items():
        where = f"{path}: section {name!r}"
        if not isinstance(body, dict):
            raise ContractError(f"{where}: expected a mapping of limits")
        sc = SectionContract(name=str(name))
        for key, v in body.items():
            m = LIMIT_RE.match(str(key))
            if m:
                sc.limits.append(Limit(key, m.group(1), m.group(2), _num(v, where, key)))
            elif key == "period_us":
                sc.period_us = _num(v, where, key)
                if sc.period_us == 0:
                    raise ContractError(f"{where}: period_us must be greater than 0")
            elif key == "deadline_us":
                sc.deadline_us = _num(v, where, key)
            elif key == "allowed_misses":
                sc.allowed_misses = int(_num(v, where, key, integer=True))
            elif key == "min_executions":
                sc.min_executions = int(_num(v, where, key, integer=True))
            elif key == "description":
                sc.description = str(v)
            else:
                raise ContractError(
                    f"{where}: unknown key {key!r}",
                    "valid keys: " + ", ".join(sorted(PLAIN_KEYS)) +
                    ", or limits like max_exec_us, p99_response_us, max_start_latency_us")
        out.append(sc)
    return Contracts(path, out, pi_max)


class _NoDuplicates(yaml.SafeLoader):
    """YAML keeps only the last of two equal keys, which would silently drop
    limits from a section listed twice."""


def _mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"{key!r} appears twice", key_node.start_mark)
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_NoDuplicates.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def load(path: str | Path) -> Contracts:
    p = Path(path)
    if not p.exists():
        raise ContractError(f"{p}: no such contract file", "create one with: kevlens init")
    try:
        data = yaml.load(p.read_text(encoding="utf-8"), Loader=_NoDuplicates)  # a SafeLoader
    except yaml.YAMLError as e:
        raise ContractError(f"{p}: not valid YAML: {e}") from None
    return parse(data, str(p))
