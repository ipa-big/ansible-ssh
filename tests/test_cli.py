import os
import shutil
import sys

import pytest

from ansible_ssh import askpass, cli
from ansible_ssh.askpass import IDENTITY_ENV, PASSWORD_ENV
from ansible_ssh.cli import main
from ansible_ssh.inventory import parse_inventory

ID = "operation@10.10.0.161"


class Exec(Exception):
    pass


@pytest.fixture
def harness(monkeypatch, sample_list):
    rec = {"paths": [], "exec": None}

    def fake_load(path):
        rec["paths"].append(path)
        return parse_inventory(sample_list)

    def fake_exec(file, argv, env):
        rec["exec"] = (file, argv, env)
        raise Exec()

    monkeypatch.delenv(IDENTITY_ENV, raising=False)
    monkeypatch.setattr(cli, "load_inventory", fake_load)
    monkeypatch.setattr(os, "execvpe", fake_exec)
    monkeypatch.setattr(askpass, "openssh_version", lambda: None)
    monkeypatch.setattr(shutil, "which", lambda n: None)
    return rec


def test_group_without_index_prints_info_and_execs(harness, capsys):
    with pytest.raises(Exec):
        main(["docker_host"])
    err = capsys.readouterr().err
    assert "info: no index given, connecting to first member of group 'docker_host': 10.10.0.161" in err
    file, argv, env = harness["exec"]
    assert file == "ssh" and argv[-1] == "10.10.0.161"


def test_default_inventory_path(harness):
    with pytest.raises(Exec):
        main(["docker_host[0]"])
    assert harness["paths"] == ["inventory.yml"]


def test_custom_inventory_path(harness, capsys):
    with pytest.raises(Exec):
        main(["-i", "x/inv.ini", "docker_host[1]"])
    assert harness["paths"] == ["x/inv.ini"]
    assert harness["exec"][1][-1] == "10.10.0.162"
    assert "info:" not in capsys.readouterr().err


def test_password_note_when_no_mechanism(harness, capsys):
    with pytest.raises(Exec):
        main(["10.10.0.161"])
    err = capsys.readouterr().err
    assert "note: cannot pass the password automatically" in err and "s3cret" not in err


def test_print_redacts_password(harness, capsys):
    assert main(["--print", "10.10.0.161"]) == 0
    out = capsys.readouterr().out
    assert "ProxyCommand=" in out and "<redacted>" in out and "s3cret" not in out
    assert harness["exec"] is None


def test_print_without_password(harness, capsys):
    assert main(["--print", "10.10.0.162"]) == 0
    out = capsys.readouterr().out
    assert out.strip().endswith("10.10.0.162") and "<redacted>" not in out


def test_error_exit_code(harness, capsys):
    assert main(["nope"]) == 2
    assert capsys.readouterr().err.startswith("error: no host or group named 'nope'")
    assert harness["exec"] is None


def test_invalid_target_exit_code(harness, capsys):
    assert main(["web[-1]"]) == 2
    assert capsys.readouterr().err.startswith("error: invalid target 'web[-1]'")


def test_helper_mode(monkeypatch, capsys):
    monkeypatch.setenv(IDENTITY_ENV, ID)
    monkeypatch.setenv(PASSWORD_ENV, "s3cret")
    monkeypatch.setattr(sys, "argv", ["ansible-ssh", f"{ID}'s password: "])
    assert main() == 0
    assert capsys.readouterr().out == "s3cret\n"


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0 and "0.1.0" in capsys.readouterr().out


def test_exec_failure_is_an_error(harness, monkeypatch, capsys):
    def missing(file, argv, env):
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(os, "execvpe", missing)
    assert main(["10.10.0.162"]) == 2
    assert capsys.readouterr().err.startswith("error: cannot run ssh:")
