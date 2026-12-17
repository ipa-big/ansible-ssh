import getpass
import os
import shutil
import subprocess

import pytest

from ansible_ssh import askpass
from ansible_ssh.askpass import (
    IDENTITY_ENV,
    PASSWORD_ENV,
    askpass_answer,
    openssh_version,
    prepare_launch,
    run_askpass,
)
from ansible_ssh.sshcmd import SshCommand

ID = "operation@10.10.0.161"


@pytest.mark.parametrize("prompt", [f"{ID}'s password: ", f"({ID}) Password: "])
def test_answers_target_prompts(prompt):
    assert askpass_answer(prompt, ID, "pw") == "pw"


@pytest.mark.parametrize(
    "prompt",
    [
        "ubuntu@10.17.164.200's password: ",
        "Enter passphrase for key '/k': ",
        f"Are you sure you want to continue connecting ({ID}) (yes/no)? ",
        "operation@10.10.0.1611's password: ",
    ],
)
def test_refuses_other_prompts(prompt):
    assert askpass_answer(prompt, ID, "pw") is None


def test_run_askpass_prints(capsys):
    assert run_askpass(["x", f"{ID}'s password: "], {PASSWORD_ENV: "pw", IDENTITY_ENV: ID}) == 0
    assert capsys.readouterr().out == "pw\n"


def test_run_askpass_refuses(monkeypatch, capsys):
    monkeypatch.setattr(askpass, "ask_tty", lambda prompt, echo: None)
    assert run_askpass(["x", "Enter passphrase for key '/k': "], {PASSWORD_ENV: "pw", IDENTITY_ENV: ID}) == 1
    assert capsys.readouterr().out == ""


def test_run_askpass_no_prompt(monkeypatch, capsys):
    monkeypatch.setattr(askpass, "ask_tty", lambda prompt, echo: None)
    assert run_askpass(["x"], {PASSWORD_ENV: "pw", IDENTITY_ENV: ID}) == 1
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "out,expected",
    [
        ("OpenSSH_8.9p1 Ubuntu-3ubuntu0.1, OpenSSL 3.0.2 15 Mar 2022", (8, 9)),
        ("OpenSSH_7.4p1, OpenSSL 1.0.2k-fips", (7, 4)),
        ("garbage", None),
    ],
)
def test_openssh_version(monkeypatch, out, expected):
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", out))
    assert openssh_version() == expected


def test_openssh_version_missing_ssh(monkeypatch):
    def boom(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(subprocess, "run", boom)
    assert openssh_version() is None


def _cmd(password="pw", user="operation"):
    return SshCommand(argv=["ssh", "10.10.0.161"], address="10.10.0.161", user=user, password=password)


@pytest.fixture(autouse=True)
def no_ssh_g(monkeypatch):
    """ssh -G fails by default so identity falls back to user@address."""
    real_run = subprocess.run

    def fake_run(cmd, **kw):
        if cmd[:2] == ["ssh", "-G"]:
            return subprocess.CompletedProcess(cmd, 255, "", "ssh: not here")
        return real_run(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)


@pytest.fixture
def exe(tmp_path):
    path = tmp_path / "ansible-ssh"
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return str(path)


def test_launch_no_password():
    launch = prepare_launch(_cmd(password=None), "/x", {"A": "1"})
    assert launch.argv == ["ssh", "10.10.0.161"] and launch.env == {"A": "1"} and launch.note is None


def test_launch_askpass(monkeypatch, exe):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    launch = prepare_launch(_cmd(), exe, {"A": "1"})
    assert launch.argv == ["ssh", "10.10.0.161"]
    assert launch.env["SSH_ASKPASS"] == exe
    assert launch.env["SSH_ASKPASS_REQUIRE"] == "force"
    assert launch.env[PASSWORD_ENV] == "pw"
    assert launch.env[IDENTITY_ENV] == ID
    assert launch.env["A"] == "1"
    assert "pw" not in launch.argv and launch.note is None


def test_launch_askpass_needs_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    monkeypatch.setattr(shutil, "which", lambda n: None)
    launch = prepare_launch(_cmd(), str(tmp_path / "missing"), {})
    assert "SSH_ASKPASS" not in launch.env
    assert launch.note.startswith("note: cannot pass the password")


def test_launch_sshpass(monkeypatch, exe):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (7, 4))
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/sshpass" if n == "sshpass" else None)
    launch = prepare_launch(_cmd(), exe, {})
    assert launch.argv == ["sshpass", "-P", ID, "-e", "ssh", "10.10.0.161"]  # Important 3
    assert launch.env["SSHPASS"] == "pw" and "SSH_ASKPASS" not in launch.env


def test_launch_fallback_note(monkeypatch, exe):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (7, 4))
    monkeypatch.setattr(shutil, "which", lambda n: None)
    launch = prepare_launch(_cmd(), exe, {})
    assert launch.argv == ["ssh", "10.10.0.161"]
    assert launch.note == "note: cannot pass the password automatically (needs OpenSSH >= 8.4 or sshpass); ssh will prompt"
    assert "pw" not in launch.env.values()


def test_launch_default_user(monkeypatch, exe):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    monkeypatch.setattr(getpass, "getuser", lambda: "me")
    launch = prepare_launch(_cmd(user=None), exe, {})
    assert launch.env[IDENTITY_ENV] == "me@10.10.0.161"


# Final review Important 1: prompts the helper doesn't answer go to the terminal
@pytest.mark.parametrize(
    "prompt,echo",
    [
        ("Are you sure you want to continue connecting (yes/no/[fingerprint])? ", True),
        ("Enter passphrase for key '/k': ", False),
        ("ubuntu@10.17.164.200's password: ", False),
    ],
)
def test_run_askpass_unanswered_goes_to_tty(monkeypatch, capsys, prompt, echo):
    asked = []
    monkeypatch.setattr(askpass, "ask_tty", lambda p, e: asked.append((p, e)) or "typed")
    assert run_askpass(["x", prompt], {PASSWORD_ENV: "pw", IDENTITY_ENV: ID}) == 0
    assert asked == [(prompt, echo)]
    assert capsys.readouterr().out == "typed\n"


def test_run_askpass_confirm_hint_echoes(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(askpass, "ask_tty", lambda p, e: asked.append(e) or "yes")
    env = {PASSWORD_ENV: "pw", IDENTITY_ENV: ID, "SSH_ASKPASS_PROMPT": "confirm"}
    assert run_askpass(["x", "Allow use of key?"], env) == 0
    assert asked == [True]


def test_run_askpass_notification_only(monkeypatch, capsys):
    shown = []
    monkeypatch.setattr(askpass, "show_tty", lambda p: shown.append(p))
    env = {PASSWORD_ENV: "pw", IDENTITY_ENV: ID, "SSH_ASKPASS_PROMPT": "none"}
    assert run_askpass(["x", "Confirm user presence for key"], env) == 0
    assert shown == ["Confirm user presence for key"] and capsys.readouterr().out == ""


# Final review Important 2: identity comes from ssh -G and matching ignores case
def test_answer_case_insensitive_host():
    assert askpass_answer("operation@web01.example's password: ", "operation@WEB01.example", "pw") == "pw"


def test_launch_identity_from_ssh_g(monkeypatch, exe):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "user alice\nhostname web.example.com\nport 22\n", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    cmd = SshCommand(argv=["ssh", "-p", "22", "web"], address="web", user=None, password="pw")
    launch = prepare_launch(cmd, exe, {})
    assert seen == [["ssh", "-G", "-p", "22", "web"]]
    assert launch.env[IDENTITY_ENV] == "alice@web.example.com"
