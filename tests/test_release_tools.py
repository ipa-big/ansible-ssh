import os
import subprocess
import sys

import pytest

from conftest import REPO, VERSION
from release_tools import changelog_section, check_release, read_version

CL = "# Changelog\n\n## [0.2.0] - 2026-12-20\n\n- New thing\n\n## [0.1.0] - 2026-12-17\n\n- First release\n"
SCRIPT = os.path.join(REPO, "scripts", "release_tools.py")


def test_read_version(tmp_path):
    init = tmp_path / "__init__.py"
    init.write_text('"""doc"""\n\n__version__ = "1.2.3"\n')
    assert read_version(str(init)) == "1.2.3"


def test_read_version_repo():
    assert read_version(os.path.join(REPO, "src", "ansible_ssh", "__init__.py")) == VERSION


def test_section_found():
    assert changelog_section(CL, "0.2.0") == "- New thing"


def test_section_last():
    assert changelog_section(CL, "0.1.0") == "- First release"


def test_section_plain_heading():
    assert changelog_section("## 0.3.0\n\nx\n", "0.3.0") == "x"


@pytest.mark.parametrize("v", ["0.2.01", "10.2.0", "0.2"])  # Review Focus 1
def test_section_no_prefix_match(v):
    assert changelog_section(CL, v) is None


def test_check_ok():
    assert check_release("v0.2.0", "0.2.0", CL) == []


def test_check_tag_mismatch():
    assert check_release("v0.2.1", "0.2.0", CL) == ["tag v0.2.1 does not match version v0.2.0"]


def test_check_missing_section():
    assert check_release("v0.3.0", "0.3.0", CL) == ["CHANGELOG.md has no section for 0.3.0"]


def test_check_bad_version():
    assert "version 0.3 is not MAJOR.MINOR.PATCH" in check_release("v0.3", "0.3", CL)


def test_repo_changelog_has_current_version():
    with open(os.path.join(REPO, "CHANGELOG.md"), encoding="utf-8") as fh:
        text = fh.read()
    version = read_version(os.path.join(REPO, "src", "ansible_ssh", "__init__.py"))
    assert changelog_section(text, version)


def test_pyproject_version_is_dynamic():
    with open(os.path.join(REPO, "pyproject.toml"), encoding="utf-8") as fh:
        text = fh.read()
    assert 'dynamic = ["version"]' in text
    assert 'attr = "ansible_ssh.__version__"' in text
    assert 'version = "' not in text


def _cli(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], cwd=REPO, capture_output=True, text=True)


def test_cli_check_exit_codes():
    assert _cli("check", f"v{VERSION}").returncode == 0
    bad = _cli("check", "v9.9.9")
    assert bad.returncode == 1 and "does not match" in bad.stderr


def test_cli_notes_and_version():
    notes = _cli("notes", VERSION)
    assert notes.returncode == 0 and notes.stdout.strip()
    assert _cli("notes", "9.9.9").returncode == 1
    assert _cli("version").stdout.strip() == VERSION
