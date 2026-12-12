"""kevlens run, with ssh/scp replaced by a fake target that serves a trace."""
import shutil
import subprocess

import pytest

from kevlens import remote
from kevlens.cli import main
from kevlens.errors import KevlensError
from synth import TraceBuilder


class FakeTarget:
    def __init__(self, tmp_path, capture_status=0, ok=True):
        self.calls = []
        self.trace = TraceBuilder().name(1, "loop").periodic(1, 50, 1000, 100).write(tmp_path / "t.jsonl")
        self.status, self.ok = capture_status, ok

    def run(self, argv, text=True, capture_output=True):
        self.calls.append(argv)
        tool = argv[0]
        if tool == "scp":
            src, dst = argv[-2], argv[-1]
            if src.startswith("root@") and src.endswith(".jsonl"):
                shutil.copy(self.trace, dst)
            return subprocess.CompletedProcess(argv, 0, "", "")
        cmd = argv[-1]
        if "kevlens-capture" in cmd:
            out = cmd.split(" -o ")[1].split(" ")[0]
            if not self.ok:
                return subprocess.CompletedProcess(argv, 70, "", "kevlens-capture: error: tracelogger failed\n")
            return subprocess.CompletedProcess(argv, self.status, out + "\n", "")
        return subprocess.CompletedProcess(argv, 0, "/system/bin/tracelogger\n", "")


@pytest.fixture
def tools(tmp_path):
    d = tmp_path / "tools"
    d.mkdir()
    for t in remote.DEFAULT_TOOLS:
        (d / t).write_text("x")
    return d


def run(tmp_path, tools, fake, *extra):
    return main(["run", "-t", "root@qnx", "-p", "2222", "-i", "key", "--tools", str(tools),
                 "--out", str(tmp_path / "caps"), *extra, "--", "./app", "-n", "5"])


def test_run_uploads_captures_fetches_and_checks(tmp_path, tools, monkeypatch, capsys):
    fake = FakeTarget(tmp_path)
    monkeypatch.setattr(remote.subprocess, "run", fake.run)
    c = tmp_path / "k.yaml"
    c.write_text("version: 1\nsections:\n  loop: {max_exec_us: 500}\n")
    assert run(tmp_path, tools, fake, "-c", str(c)) == 0
    tools_cmds = [a[0] for a in fake.calls]
    assert tools_cmds.count("scp") == 2 and "ssh" in tools_cmds
    capture = next(a[-1] for a in fake.calls if "kevlens-capture" in a[-1])
    assert "./kevlens-capture -q -s 5 -o /data/kevlens/captures/app-" in capture and "./app -n 5" in capture
    ssh = next(a for a in fake.calls if a[0] == "ssh")
    assert ["-p", "2222"] == ssh[ssh.index("-p"):ssh.index("-p") + 2] and "root@qnx" in ssh
    assert len(list((tmp_path / "caps").glob("*.jsonl"))) == 1
    assert "PASSED" in capsys.readouterr().out


def test_capture_failure_is_reported(tmp_path, tools, monkeypatch, capsys):
    monkeypatch.setattr(remote.subprocess, "run", FakeTarget(tmp_path, ok=False).run)
    assert run(tmp_path, tools, None) == 2
    err = capsys.readouterr().err
    assert "capture failed on the target" in err and "tracelogger failed" in err


def test_missing_tools(tmp_path, monkeypatch):
    with pytest.raises(KevlensError, match="not found"):
        remote.find_tools(str(tmp_path / "nowhere"))


def test_command_required(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(remote.subprocess, "run", FakeTarget(tmp_path).run)
    with pytest.raises(KevlensError, match="no command"):
        remote.run_capture(remote.Target("root@qnx"), [], 5, tmp_path, [], str(tools), True, False)


def test_run_passes_tracelogger_args_quoted(tmp_path, tools, monkeypatch):
    fake = FakeTarget(tmp_path)
    monkeypatch.setattr(remote.subprocess, "run", fake.run)
    c = tmp_path / "k.yaml"
    c.write_text("version: 1\nsections:\n  loop: {max_exec_us: 500}\n")
    assert run(tmp_path, tools, fake, "-c", str(c), "--tracelogger-args", "-k 64 -b 256") == 0
    capture = next(a[-1] for a in fake.calls if "kevlens-capture" in a[-1])
    assert "-t '-k 64 -b 256' ./app" in capture
