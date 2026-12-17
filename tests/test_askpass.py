import getpass
import os
import shlex
import shutil
import subprocess
import sys

import pytest

from ansible_ssh import askpass
from ansible_ssh.askpass import (
    IDENTITY_ENV,
    PASSWORD_FILE_ENV,
    askpass_script,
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


@pytest.fixture
def penv(tmp_path):
    """Helper-mode environment: password in a file, as prepare_launch arranges it."""
    pw = tmp_path / "pw"
    pw.write_text("pw")
    return {PASSWORD_FILE_ENV: str(pw), IDENTITY_ENV: ID}


def test_run_askpass_prints(capsys, penv):
    assert run_askpass(["x", f"{ID}'s password: "], penv) == 0
    assert capsys.readouterr().out == "pw\n"


def test_run_askpass_refuses(monkeypatch, capsys, penv):
    monkeypatch.setattr(askpass, "ask_tty", lambda prompt, echo: None)
    assert run_askpass(["x", "Enter passphrase for key '/k': "], penv) == 1
    assert capsys.readouterr().out == ""


def test_run_askpass_no_prompt(monkeypatch, capsys, penv):
    monkeypatch.setattr(askpass, "ask_tty", lambda prompt, echo: None)
    assert run_askpass(["x"], penv) == 1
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


WD = "/run/ansible-ssh-x"


def test_launch_no_password():
    launch = prepare_launch(_cmd(password=None), {"A": "1"}, None)
    assert launch.argv == ["ssh", "10.10.0.161"] and launch.env == {"A": "1"}
    assert launch.note is None and launch.files == {}


def test_launch_askpass(monkeypatch):  # deferred minors 6 and 7
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    launch = prepare_launch(_cmd(), {"A": "1"}, WD)
    pw, helper = os.path.join(WD, "password"), os.path.join(WD, "askpass")
    assert launch.argv == ["ssh", "10.10.0.161"]
    assert launch.env == {
        "A": "1",
        "SSH_ASKPASS": helper,
        "SSH_ASKPASS_REQUIRE": "force",
        PASSWORD_FILE_ENV: pw,
        IDENTITY_ENV: ID,
    }
    assert launch.files[pw] == ("pw", 0o600)
    assert launch.files[helper][1] == 0o700
    assert "pw" not in launch.env.values() and "pw" not in launch.argv and launch.note is None


def test_launch_sshpass(monkeypatch):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (7, 4))
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/sshpass" if n == "sshpass" else None)
    launch = prepare_launch(_cmd(), {}, WD)
    pw = os.path.join(WD, "password")
    assert launch.argv == ["sshpass", "-P", ID, "-f", pw, "ssh", "10.10.0.161"]
    assert launch.files == {pw: ("pw", 0o600)}
    assert "SSHPASS" not in launch.env and "SSH_ASKPASS" not in launch.env


def test_launch_fallback_note(monkeypatch):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (7, 4))
    monkeypatch.setattr(shutil, "which", lambda n: None)
    launch = prepare_launch(_cmd(), {}, WD)
    assert launch.argv == ["ssh", "10.10.0.161"] and launch.files == {}
    assert launch.note == "note: cannot pass the password automatically (needs OpenSSH >= 8.4 or sshpass); ssh will prompt"


def test_launch_default_user(monkeypatch):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    monkeypatch.setattr(getpass, "getuser", lambda: "me")
    launch = prepare_launch(_cmd(user=None), {}, WD)
    assert launch.env[IDENTITY_ENV] == "me@10.10.0.161"


def test_askpass_script_runs_helper_with_this_python():
    script = askpass_script("/opt/py/bin/python3", "/opt/site-packages")
    assert script.startswith("#!/bin/sh\n")
    words = shlex.split(script.splitlines()[1])
    assert words[:3] == ["exec", "/opt/py/bin/python3", "-c"]
    assert "/opt/site-packages" in words[3] and "askpass" in words[3]
    assert words[4] == "$@"


def test_askpass_script_python_snippet_runs_helper(tmp_path, penv, monkeypatch):
    """The -c snippet imports the package from the given directory and answers the prompt."""
    snippet = shlex.split(askpass_script(sys.executable, os.path.abspath("src")).splitlines()[1])[3]
    env = dict(os.environ, **penv)
    out = subprocess.run(
        [sys.executable, "-c", snippet, f"{ID}'s password: "], env=env, capture_output=True, text=True
    )
    assert out.returncode == 0 and out.stdout == "pw\n"


def test_run_askpass_missing_password_file(monkeypatch, capsys):
    monkeypatch.setattr(askpass, "ask_tty", lambda p, e: None)
    env = {PASSWORD_FILE_ENV: "/nonexistent/pw", IDENTITY_ENV: ID}
    assert run_askpass(["x", f"{ID}'s password: "], env) == 1


# Final review Important 1: prompts the helper doesn't answer go to the terminal
@pytest.mark.parametrize(
    "prompt,echo",
    [
        ("Are you sure you want to continue connecting (yes/no/[fingerprint])? ", True),
        ("Enter passphrase for key '/k': ", False),
        ("ubuntu@10.17.164.200's password: ", False),
    ],
)
def test_run_askpass_unanswered_goes_to_tty(monkeypatch, capsys, penv, prompt, echo):
    asked = []
    monkeypatch.setattr(askpass, "ask_tty", lambda p, e: asked.append((p, e)) or "typed")
    assert run_askpass(["x", prompt], penv) == 0
    assert asked == [(prompt, echo)]
    assert capsys.readouterr().out == "typed\n"


def test_run_askpass_confirm_hint_echoes(monkeypatch, capsys, penv):
    asked = []
    monkeypatch.setattr(askpass, "ask_tty", lambda p, e: asked.append(e) or "yes")
    env = dict(penv, SSH_ASKPASS_PROMPT="confirm")
    assert run_askpass(["x", "Allow use of key?"], env) == 0
    assert asked == [True]


def test_run_askpass_notification_only(monkeypatch, capsys, penv):
    shown = []
    monkeypatch.setattr(askpass, "show_tty", lambda p: shown.append(p))
    env = dict(penv, SSH_ASKPASS_PROMPT="none")
    assert run_askpass(["x", "Confirm user presence for key"], env) == 0
    assert shown == ["Confirm user presence for key"] and capsys.readouterr().out == ""


# Final review Important 2: identity comes from ssh -G and matching ignores case
def test_answer_case_insensitive_host():
    assert askpass_answer("operation@web01.example's password: ", "operation@WEB01.example", "pw") == "pw"


def test_launch_identity_from_ssh_g(monkeypatch):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "user alice\nhostname web.example.com\nport 22\n", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    cmd = SshCommand(argv=["ssh", "-p", "22", "web"], address="web", user=None, password="pw")
    launch = prepare_launch(cmd, {}, WD)
    assert seen == [["ssh", "-G", "-p", "22", "web"]]
    assert launch.env[IDENTITY_ENV] == "alice@web.example.com"


# deferred minor: a running session must not pick up a newer archive installed mid-session
def test_launch_copies_zipapp_into_workdir(monkeypatch, tmp_path):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    archive = tmp_path / "ansible-ssh"
    archive.write_bytes(b"PK-fake-archive")
    monkeypatch.setattr(askpass, "_package_parent", lambda: str(archive))
    launch = prepare_launch(_cmd(), {}, WD)
    copy = os.path.join(WD, "ansible-ssh.pyz")
    assert launch.files[copy] == (b"PK-fake-archive", 0o600)
    helper = launch.files[os.path.join(WD, "askpass")][0]
    assert repr(copy) in helper and repr(str(archive)) not in helper


def test_launch_source_tree_not_copied(monkeypatch, tmp_path):
    monkeypatch.setattr(askpass, "openssh_version", lambda: (9, 6))
    monkeypatch.setattr(askpass, "_package_parent", lambda: str(tmp_path))
    launch = prepare_launch(_cmd(), {}, WD)
    assert set(launch.files) == {os.path.join(WD, "password"), os.path.join(WD, "askpass")}
    assert repr(str(tmp_path)) in launch.files[os.path.join(WD, "askpass")][0]
