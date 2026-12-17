import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import zipfile

import pytest

from ansible_ssh.askpass import IDENTITY_ENV, PASSWORD_FILE_ENV, askpass_script
from build_pyz import build
from conftest import REPO, VERSION

ID = "operation@10.10.0.161"


@pytest.fixture
def built(tmp_path):
    return build(str(tmp_path / "dist"), os.path.join(REPO, "src"))


def test_build_outputs(built):
    pyz, sha = built
    assert os.path.basename(pyz) == "ansible-ssh.pyz" and os.path.basename(sha) == "ansible-ssh.pyz.sha256"
    with open(pyz, "rb") as fh:
        assert fh.read().startswith(b"#!/usr/bin/env python3\n")


def test_sha256_matches(built):
    pyz, sha = built
    with open(pyz, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    with open(sha, encoding="utf-8", newline="") as fh:
        assert fh.read() == f"{digest}  ansible-ssh.pyz\n"


def test_no_pycache_in_archive(built):
    names = zipfile.ZipFile(built[0]).namelist()
    assert "ansible_ssh/cli.py" in names and "__main__.py" in names
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(extra)
    return env


def test_pyz_version(built, tmp_path):
    out = subprocess.run([sys.executable, built[0], "--version"], cwd=str(tmp_path), env=_clean_env(),
                         capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout == f"ansible-ssh {VERSION}\n"


def test_pyz_askpass_helper(built, tmp_path):  # Review Focus 4: path with a space
    spaced = tmp_path / "my tools"
    spaced.mkdir()
    pyz = str(spaced / "ansible-ssh")
    shutil.copy(built[0], pyz)
    pw = tmp_path / "pw"
    pw.write_text("pw")
    snippet = shlex.split(askpass_script(sys.executable, pyz).splitlines()[1])[3]
    out = subprocess.run(
        [sys.executable, "-c", snippet, f"{ID}'s password: "],
        cwd=str(tmp_path),
        env=_clean_env(**{PASSWORD_FILE_ENV: str(pw), IDENTITY_ENV: ID}),
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0 and out.stdout == "pw\n", out.stderr


def test_pyz_package_parent_is_archive(built, tmp_path):
    code = (
        "import sys, os; sys.path.insert(0, sys.argv[1]); import ansible_ssh.askpass as a; "
        "print(os.path.dirname(os.path.dirname(os.path.abspath(a.__file__))))"
    )
    out = subprocess.run([sys.executable, "-c", code, built[0]], cwd=str(tmp_path), env=_clean_env(),
                         capture_output=True, text=True)
    assert os.path.normcase(out.stdout.strip()) == os.path.normcase(os.path.abspath(built[0]))


def test_pyz_exit_code_on_error(built, tmp_path):  # final review Critical 1
    out = subprocess.run([sys.executable, built[0], "-i", "missing.yml", "web"], cwd=str(tmp_path),
                         env=_clean_env(), capture_output=True, text=True)
    assert out.returncode == 2 and "inventory file not found" in out.stderr
