import os

from conftest import REPO


def _read(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_ci_runs_tests_and_shellcheck():
    ci = _read(".github", "workflows", "ci.yml")
    for needle in ("python -m pytest", "shellcheck install.sh", '"3.8"', "ubuntu-22.04", '"3.12"'):
        assert needle in ci, needle


def test_release_on_tags_only():
    rel = _read(".github", "workflows", "release.yml")
    assert 'tags: ["v*"]' in rel and "contents: write" in rel
    assert "branches" not in rel and "pull_request" not in rel


def test_release_steps_in_order():
    rel = _read(".github", "workflows", "release.yml")
    steps = ["python -m pytest", "release_tools.py check", "release_tools.py notes", "build_pyz.py",
             "ansible-ssh.pyz --version", "sha256sum -c", "gh release create"]
    positions = [rel.index(s) for s in steps]
    assert positions == sorted(positions)


def test_release_uploads_both_assets():
    rel = _read(".github", "workflows", "release.yml")
    assert "dist/ansible-ssh.pyz dist/ansible-ssh.pyz.sha256" in rel


def test_readme_install_one_liner():
    readme = _read("README.md")
    for needle in (
        "curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh",
        "--version v",
        "--prefix",
        "--uninstall",
        "## Releasing",
        "CHANGELOG.md",
    ):
        assert needle in readme, needle
