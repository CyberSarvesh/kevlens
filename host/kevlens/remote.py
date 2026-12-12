"""Run a capture on a QNX target over SSH and fetch the export.

Uses the system ``ssh`` and ``scp`` so existing keys, agents and
``~/.ssh/config`` entries work unchanged. Steps:

1. create the remote work directory;
2. upload kevlens-capture, kevlens-export and any files given with --upload;
3. run ``kevlens-capture -q -s SECS -o OUT -- command...`` on the target;
4. copy the export back and delete it from the target unless --keep-remote.
"""
from __future__ import annotations

import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .errors import KevlensError

#: Where `make -C target` puts the target binaries, relative to the repo root.
DEFAULT_TOOLS = ("kevlens-capture", "kevlens-export")


@dataclass
class Target:
    host: str
    port: int | None = None
    identity: str | None = None
    known_hosts: str | None = None
    workdir: str = "/data/kevlens"
    extra: list[str] = field(default_factory=list)

    def _opts(self, port_flag: str) -> list[str]:
        o = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
        if self.port:
            o += [port_flag, str(self.port)]
        if self.identity:
            o += ["-i", self.identity]
        if self.known_hosts:
            o += ["-o", f"UserKnownHostsFile={self.known_hosts}"]
        return o + self.extra

    def ssh(self, command: str, capture: bool = True) -> subprocess.CompletedProcess:
        argv = ["ssh", *self._opts("-p"), self.host, command]
        return subprocess.run(argv, text=True, capture_output=capture)

    def scp(self, sources: list[str], dest: str) -> None:
        argv = ["scp", "-q", *self._opts("-P"), *sources, dest]
        r = subprocess.run(argv, text=True, capture_output=True)
        if r.returncode != 0:
            raise KevlensError(f"scp failed: {r.stderr.strip() or r.returncode}",
                               "check the target address, port and key (try: ssh with the same options)")


def find_tools(tools_dir: str | None) -> list[Path]:
    cands = [Path(tools_dir)] if tools_dir else [Path("target/build/x86_64"), Path("target/build/aarch64le")]
    for d in cands:
        files = [d / t for t in DEFAULT_TOOLS]
        if all(f.exists() for f in files):
            return files
    where = tools_dir or "target/build/<arch>"
    raise KevlensError(f"kevlens-capture and kevlens-export not found in {where}",
                       "build them with: source ~/qnx800/qnxsdp-env.sh && make -C target "
                       "(or pass --tools DIR, or --no-upload if they are already on the target)")


def run_capture(tg: Target, command: list[str], secs: int, out_dir: Path, upload: list[str],
                tools_dir: str | None, push_tools: bool, keep_remote: bool, log=None, tracelogger_args: str | None = None) -> Path:
    log = log or sys.stderr
    if not command:
        raise KevlensError("no command to run on the target", "example: kevlens run -t root@qnx -- ./my_app")
    wd = tg.workdir.rstrip("/")
    r = tg.ssh(f"mkdir -p {shlex.quote(wd)}/captures && command -v tracelogger")
    if r.returncode != 0:
        raise KevlensError(f"cannot prepare {tg.host}:{wd}: {(r.stderr or r.stdout).strip()}",
                           "is the target up, reachable over SSH and running QNX with tracelogger?")
    files = [str(p) for p in find_tools(tools_dir)] if push_tools else []
    for u in upload:
        if not Path(u).exists():
            raise KevlensError(f"--upload {u}: no such file")
        files.append(u)
    if files:
        print(f"uploading {len(files)} file(s) to {tg.host}:{wd}/", file=log)
        tg.scp(files, f"{tg.host}:{wd}/")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = Path(command[0]).name
    remote_out = f"{wd}/captures/{name}-{stamp}.jsonl"
    cmd = " ".join(shlex.quote(c) for c in command)
    tl = f"-t {shlex.quote(tracelogger_args)} " if tracelogger_args else ""
    remote = (f"cd {shlex.quote(wd)} && ./kevlens-capture -q -s {int(secs)} -o {shlex.quote(remote_out)} "
              f"{tl}{cmd}")
    print(f"capturing {secs}s on {tg.host}: {cmd}", file=log)
    r = tg.ssh(remote)
    if r.stdout:
        for line in r.stdout.splitlines():
            if line.strip() != remote_out:
                print(f"  target: {line}", file=log)
    if r.stderr:
        for line in r.stderr.strip().splitlines():
            print(f"  target: {line}", file=log)
    if r.returncode == 70 or remote_out not in (r.stdout or ""):
        raise KevlensError(f"capture failed on the target (exit {r.returncode})",
                           "see the target output above; is the kernel procnto-smp-instr?")
    if r.returncode != 0:
        print(f"note: the command exited with status {r.returncode} on the target", file=log)

    out_dir.mkdir(parents=True, exist_ok=True)
    local = out_dir / Path(remote_out).name
    tg.scp([f"{tg.host}:{remote_out}"], str(local))
    if not keep_remote:
        tg.ssh(f"rm -f {shlex.quote(remote_out)}")
    print(f"fetched {local} ({local.stat().st_size / 1e6:.1f} MB)", file=log)
    return local
