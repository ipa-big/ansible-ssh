"""Workflow checks. The release workflow's own shell steps are executed (with a stub `gh`)."""

import os
import shutil
import stat
import subprocess

import pytest

from conftest import REPO, VERSION

yaml = pytest.importorskip("yaml")


def _workflow(name):
    with open(os.path.join(REPO, ".github", "workflows", name), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _on(doc):
    return doc.get("on", doc.get(True))  # PyYAML reads the bare key `on` as True


def test_ci_triggers_once_per_change():  # deferred minor: no double runs on PR branches
    on = _on(_workflow("ci.yml"))
    assert on["push"] == {"branches": ["main"]}
    assert "pull_request" in on


def test_ci_jobs():
    jobs = _workflow("ci.yml")["jobs"]
    matrix = jobs["test"]["strategy"]["matrix"]["include"]
    assert {"python": "3.8", "os": "ubuntu-22.04"} in matrix
    assert {"python": "3.12", "os": "ubuntu-latest"} in matrix
    runs = " ".join(s.get("run", "") for s in jobs["test"]["steps"])
    assert "python -m pytest" in runs and "pyyaml" in runs
    assert any(s.get("run") == "shellcheck install.sh" for s in jobs["shellcheck"]["steps"])


def test_release_trigger_and_permissions():
    doc = _workflow("release.yml")
    assert _on(doc) == {"push": {"tags": ["v*"]}}
    assert doc["permissions"] == {"contents": "write"}


def _release_steps():
    steps = _workflow("release.yml")["jobs"]["release"]["steps"]
    return [s for s in steps if "run" in s and s.get("name") != "Run tests"]


@pytest.fixture
def workdir(tmp_path):
    if os.name != "posix" or shutil.which("bash") is None or shutil.which("sha256sum") is None:
        pytest.skip("release steps run on Linux")
    repo = tmp_path / "repo"
    shutil.copytree(REPO, str(repo), ignore=shutil.ignore_patterns(".git", "dist", "__pycache__", ".superpowers"))
    stub = tmp_path / "stub"
    stub.mkdir()
    gh = stub / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$GH_ARGS"\n')
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    py = stub / "python"
    py.write_text('#!/bin/sh\nexec python3 "$@"\n')
    py.chmod(0o755)
    return repo, stub, tmp_path / "gh-args"


def _run_steps(workdir, tag):
    repo, stub, gh_args = workdir
    env = dict(os.environ, GITHUB_REF_NAME=tag, GH_ARGS=str(gh_args), PATH=f"{stub}:{os.environ['PATH']}")
    for step in _release_steps():
        out = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=str(repo), env=env,
                             capture_output=True, text=True)
        if out.returncode != 0:
            return step["name"], out
    return None, None


def test_release_steps_publish(workdir):  # deferred minor: run the real steps, not string checks
    repo, _, gh_args = workdir
    failed, out = _run_steps(workdir, f"v{VERSION}")
    assert failed is None, (failed, out and out.stderr)
    args = gh_args.read_text().splitlines()
    assert args[:4] == ["release", "create", f"v{VERSION}", "dist/ansible-ssh.pyz"]
    assert "dist/ansible-ssh.pyz.sha256" in args and "--notes-file" in args
    assert (repo / "notes.md").read_text().strip()


def test_release_steps_reject_wrong_tag(workdir):
    _, _, gh_args = workdir
    failed, out = _run_steps(workdir, "v9.9.9")
    assert failed == "Check tag, version and changelog" and "does not match" in out.stderr
    assert not gh_args.exists()


def test_readme_install_one_liner():
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    for needle in (
        "curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh",
        "--version v",
        "--prefix",
        "--uninstall",
        "## Releasing",
        "CHANGELOG.md",
    ):
        assert needle in readme, needle
