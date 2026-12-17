import os
import signal
import subprocess
import sys

import pytest

from ansible_ssh import launcher
from ansible_ssh.askpass import Launch
from ansible_ssh.launcher import run_launch


class Exec(Exception):
    pass


class Stderr:
    def __init__(self):
        self.flushed = False

    def write(self, s):
        self.flushed = False
        return len(s)

    def flush(self):
        self.flushed = True


def test_exec_without_files_flushes_first(monkeypatch, tmp_path):  # deferred minor 2
    err = Stderr()
    monkeypatch.setattr(sys, "stderr", err)
    wd = tmp_path / "wd"
    wd.mkdir()
    seen = {}

    def fake_exec(file, argv, env):
        seen.update(file=file, argv=argv, env=env, flushed=err.flushed, wd_exists=wd.exists())
        raise Exec()

    monkeypatch.setattr(os, "execvpe", fake_exec)
    with pytest.raises(Exec):
        run_launch(Launch(["ssh", "h"], {"A": "1"}, None, {}), str(wd))
    assert seen == {"file": "ssh", "argv": ["ssh", "h"], "env": {"A": "1"}, "flushed": True, "wd_exists": False}


def test_exec_failure(monkeypatch, capsys):
    def missing(file, argv, env):
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(os, "execvpe", missing)
    assert run_launch(Launch(["ssh", "h"], {}, None, {}), None) == 2
    assert capsys.readouterr().err.startswith("error: cannot run ssh:")


def _spawn_case(monkeypatch, tmp_path, result):
    wd = tmp_path / "wd"
    wd.mkdir()
    pw = str(wd / "password")
    seen = {}

    def fake_call(argv, env):
        seen.update(argv=argv, env=env, content=open(pw).read(), handler=signal.getsignal(signal.SIGINT),
                    term=signal.getsignal(signal.SIGTERM))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(subprocess, "call", fake_call)
    launch = Launch(["ssh", "h"], {"X": pw}, None, {pw: ("s3cret", 0o600)})
    return wd, seen, run_launch(launch, str(wd))


def test_spawn_with_files_cleans_up(monkeypatch, tmp_path):  # deferred minor 6
    before = signal.getsignal(signal.SIGINT)
    wd, seen, rc = _spawn_case(monkeypatch, tmp_path, 3)
    assert rc == 3
    assert seen["argv"] == ["ssh", "h"] and seen["content"] == "s3cret"
    assert callable(seen["handler"]) and seen["handler"] not in (signal.SIG_IGN, signal.SIG_DFL)
    assert seen["term"] is seen["handler"]  # closing the terminal / kill must not skip cleanup
    assert signal.getsignal(signal.SIGINT) == before
    assert not wd.exists()


def test_spawn_killed_by_signal(monkeypatch, tmp_path):
    _, _, rc = _spawn_case(monkeypatch, tmp_path, -9)
    assert rc == 137


def test_spawn_failure_cleans_up(monkeypatch, tmp_path, capsys):
    wd, _, rc = _spawn_case(monkeypatch, tmp_path, FileNotFoundError(2, "No such file or directory"))
    assert rc == 2 and not wd.exists()
    assert capsys.readouterr().err.startswith("error: cannot run ssh:")


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX-only")
def test_files_written_with_mode(monkeypatch, tmp_path):
    wd = tmp_path / "wd"
    wd.mkdir()
    modes = {}

    def fake_call(argv, env):
        for name in ("password", "askpass"):
            modes[name] = os.stat(wd / name).st_mode & 0o777
        return 0

    monkeypatch.setattr(subprocess, "call", fake_call)
    files = {str(wd / "password"): ("pw", 0o600), str(wd / "askpass"): ("#!/bin/sh\n", 0o700)}
    assert run_launch(Launch(["ssh", "h"], {}, None, files), str(wd)) == 0
    assert modes == {"password": 0o600, "askpass": 0o700}


def test_writes_bytes_files(monkeypatch, tmp_path):
    wd = tmp_path / "wd"
    wd.mkdir()
    seen = {}

    def fake_call(argv, env):
        seen["bytes"] = (wd / "a.pyz").read_bytes()
        return 0

    monkeypatch.setattr(subprocess, "call", fake_call)
    files = {str(wd / "a.pyz"): (b"\x00PK\xff", 0o600)}
    assert run_launch(Launch(["ssh", "h"], {}, None, files), str(wd)) == 0
    assert seen["bytes"] == b"\x00PK\xff"
