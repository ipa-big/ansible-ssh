# Releases and Install Script Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Single-sourced versioning, a tag-triggered GitHub Release that ships `ansible-ssh.pyz` + checksum, and an `install.sh` one-liner that installs, updates and uninstalls it.

**Architecture:** Two stdlib-only Python scripts under `scripts/` do the work that CI and developers share: `release_tools.py` (version/tag/changelog checks, notes extraction) and `build_pyz.py` (zipapp + sha256). GitHub Actions workflows call those scripts. `install.sh` is POSIX sh and is tested by pytest through `sh`, using `file://` URLs via an undocumented base-URL override.

**Tech Stack:** Python ≥ 3.8 stdlib (`zipapp`, `hashlib`), POSIX sh, GitHub Actions, pytest, shellcheck.

**Spec:** `docs/superpowers/specs/2026-12-17-releases-and-install-design.md`

## Global Constraints

- Version source: `__version__` in `src/ansible_ssh/__init__.py` only; `pyproject.toml` uses `dynamic = ["version"]` with `[tool.setuptools.dynamic] version = {attr = "ansible_ssh.__version__"}`.
- Tags: `v` + version (e.g. `v0.1.0`). First release `v0.1.0`.
- Release assets: `ansible-ssh.pyz` (shebang `#!/usr/bin/env python3`, entry `ansible_ssh.cli:main`) and `ansible-ssh.pyz.sha256` in `sha256sum` format (`<hex>  ansible-ssh.pyz\n`).
- Download URLs: `https://github.com/ipa-big/ansible-ssh/releases/latest/download/<asset>` and `https://github.com/ipa-big/ansible-ssh/releases/download/<tag>/<asset>`.
- Installer: POSIX sh; needs `curl` or `wget`, `python3` ≥ 3.8, `sha256sum`; never requires root; touches nothing outside the install dir (and its own temp dir).
- Install dir: `--prefix DIR`, else `/usr/local/bin` if uid 0, else `$HOME/.local/bin`; file name `ansible-ssh`, mode 0755.
- Nothing in the existing CLI behaviour changes.

## Review Focus

1. A tag pushed for a version whose `CHANGELOG.md` heading has extra text (`## [0.2.0] - 2026-12-20`) → section still found; a heading for `0.2.0` must not match `0.2.01`/`10.2.0`. Test in Task 1.
2. `install.sh` run when an older `ansible-ssh` exists and the download or checksum fails → the old file is untouched and the exit code is non-zero. Test in Task 3.
3. `install.sh --version 0.2.0` (without the `v`) → treated as `v0.2.0`. Test in Task 3.
4. The installed `.pyz` used from a directory path containing spaces → askpass wrapper still works (quoting in `askpass_script`). Test in Task 2.
5. `HOME` unset or the install dir not writable → clear error, non-zero exit, no partial file. Test in Task 3.

---

## File Structure

```
src/ansible_ssh/__init__.py        # __version__ (unchanged value 0.1.0)
pyproject.toml                     # version becomes dynamic
CHANGELOG.md                       # "## [0.1.0] - 2026-12-17" section
scripts/release_tools.py           # version/tag/changelog checks + notes extraction (CLI + functions)
scripts/build_pyz.py               # builds dist/ansible-ssh.pyz + .sha256 (CLI + function)
install.sh                         # installer
.github/workflows/ci.yml           # tests + shellcheck on push/PR
.github/workflows/release.yml      # tag -> checks, build, smoke test, GitHub Release
tests/test_release_tools.py
tests/test_build_pyz.py
tests/test_install_sh.py
README.md                          # Install + Releasing sections
```

Scripts are imported by tests via `sys.path.insert(0, "scripts")` in a `tests/conftest.py` addition (or `importlib` by path) — not packaged.

---

### Task 1: Single-source version, CHANGELOG, release checks

**Files:**
- Modify: `pyproject.toml`, `tests/conftest.py`
- Create: `CHANGELOG.md`, `scripts/release_tools.py`, `tests/test_release_tools.py`

**Interfaces:**
- Produces (in `scripts/release_tools.py`):
  - `read_version(init_path: str = "src/ansible_ssh/__init__.py") -> str` — parses `__version__ = "X.Y.Z"` with a regex (no import).
  - `changelog_section(changelog_text: str, version: str) -> Optional[str]` — body (stripped) of the section whose heading matches `^## \[?{re.escape(version)}\]?(\s|$)`, up to the next `^## ` line; `None` if absent.
  - `check_release(tag: str, version: str, changelog_text: str) -> List[str]` — list of problems, empty when OK: `"tag {tag} does not match version v{version}"`, `"CHANGELOG.md has no section for {version}"`, `"version {version} is not MAJOR.MINOR.PATCH"`.
  - CLI: `python scripts/release_tools.py check <tag>` → prints problems to stderr, exit 1 if any, else 0. `python scripts/release_tools.py notes <version>` → prints the section to stdout (exit 1 if missing). `python scripts/release_tools.py version` → prints the version.

- [ ] **Step 1: Write failing tests** in `tests/test_release_tools.py`:

```python
CL = "# Changelog\n\n## [0.2.0] - 2026-12-20\n\n- New thing\n\n## [0.1.0] - 2026-12-17\n\n- First release\n"

def test_read_version(tmp_path):  # file with '__version__ = "1.2.3"\n' -> "1.2.3"
def test_read_version_repo():     assert read_version() == "0.1.0"
def test_section_found():         assert changelog_section(CL, "0.2.0") == "- New thing"
def test_section_last():          assert changelog_section(CL, "0.1.0") == "- First release"
def test_section_plain_heading(): assert changelog_section("## 0.3.0\n\nx\n", "0.3.0") == "x"
@pytest.mark.parametrize("v", ["0.2.01", "10.2.0", "0.2"])          # Review Focus 1
def test_section_no_prefix_match(v): assert changelog_section(CL, v) is None
def test_check_ok():              assert check_release("v0.2.0", "0.2.0", CL) == []
def test_check_tag_mismatch():    assert check_release("v0.2.1", "0.2.0", CL) == ["tag v0.2.1 does not match version v0.2.0"]
def test_check_missing_section(): assert check_release("v0.3.0", "0.3.0", CL) == ["CHANGELOG.md has no section for 0.3.0"]
def test_check_bad_version():     assert "version 0.3 is not MAJOR.MINOR.PATCH" in check_release("v0.3", "0.3", CL)
def test_repo_changelog_has_current_version():  # real CHANGELOG.md has a section for read_version()
def test_pyproject_version_is_dynamic():        # pyproject.toml contains 'dynamic = ["version"]' and 'attr = "ansible_ssh.__version__"', and no 'version = "'
def test_cli_check_exit_codes():                # subprocess: `check v0.1.0` -> 0; `check v9.9.9` -> 1 with "does not match" on stderr
```

- [ ] **Step 2: Run** `python -m pytest tests/test_release_tools.py -q` — Expected: FAIL (module not found).
- [ ] **Step 3: Implement** `scripts/release_tools.py`; write `CHANGELOG.md` (`# Changelog`, then `## [0.1.0] - 2026-12-17` listing: host / `GROUP[INDEX]` resolution through `ansible-inventory`, connection settings from inventory incl. `ProxyCommand`, key-first password fallback via askpass/sshpass, `--print`); switch `pyproject.toml` to the dynamic version; add `scripts` to `sys.path` in `tests/conftest.py`.
- [ ] **Step 4: Run** `python -m pytest -q` — Expected: all PASS.
- [ ] **Step 5: Commit** `build: single-source version, changelog and release checks`

---

### Task 2: Build the zipapp

**Files:**
- Create: `scripts/build_pyz.py`, `tests/test_build_pyz.py`
- Modify: `.gitignore` (add `dist/`)

**Interfaces:**
- Consumes: nothing from Task 1 at runtime.
- Produces: `build(out_dir: str = "dist", src_dir: str = "src") -> Tuple[str, str]` — returns `(pyz_path, sha256_path)`. Copies `src/ansible_ssh` (excluding `__pycache__`, `*.pyc`) into a temp staging dir, `zipapp.create_archive(staging, pyz_path, interpreter="/usr/bin/env python3", main="ansible_ssh.cli:main", compressed=True)`, then writes `<sha256 hex>  ansible-ssh.pyz\n`. CLI: `python scripts/build_pyz.py [--out DIR]` prints both paths.

- [ ] **Step 1: Write failing tests** in `tests/test_build_pyz.py` (each builds into `tmp_path`):

```python
def test_build_outputs(tmp_path):     # both files exist; pyz starts with b"#!/usr/bin/env python3\n"
def test_sha256_matches(tmp_path):    # sha file == f"{hashlib.sha256(pyz bytes).hexdigest()}  ansible-ssh.pyz\n"
def test_no_pycache_in_archive(tmp_path):  # zipfile names: none contain "__pycache__"; "ansible_ssh/cli.py" present
def test_pyz_version(tmp_path):       # subprocess [sys.executable, pyz, "--version"] -> stdout "ansible-ssh 0.1.0\n"
def test_pyz_askpass_helper(tmp_path):
    # Copy the pyz into a dir with a space in its name (Review Focus 4). Run the -c snippet from
    # askpass_script(sys.executable, <that pyz path>) with ANSIBLE_SSH_PASSWORD_FILE / ANSIBLE_SSH_ASKPASS_IDENTITY
    # set and argv "operation@10.10.0.161's password: " -> stdout "pw\n", returncode 0.
    # Also run it with PYTHONPATH cleared and cwd=tmp_path so only the pyz can supply the package.
def test_pyz_package_parent_is_archive(tmp_path):
    # subprocess: python -c "import sys; sys.path.insert(0, PYZ); import ansible_ssh.askpass as a, os;
    #   print(os.path.dirname(os.path.dirname(os.path.abspath(a.__file__))))" -> prints PYZ path
```

- [ ] **Step 2: Run** `python -m pytest tests/test_build_pyz.py -q` — Expected: FAIL (module not found).
- [ ] **Step 3: Implement** `scripts/build_pyz.py`; add `dist/` to `.gitignore`.
- [ ] **Step 4: Run** `python -m pytest -q` — Expected: all PASS.
- [ ] **Step 5: Commit** `build: zipapp build script with checksum`

---

### Task 3: install.sh

**Files:**
- Create: `install.sh`, `tests/test_install_sh.py`

**Interfaces:**
- Consumes: the asset names from Global Constraints; `build()` from Task 2 (tests build a real pyz to serve).
- Produces: `install.sh` with options `--version TAG`, `--prefix DIR`, `--uninstall`, `-h/--help`. Undocumented env override `ANSIBLE_SSH_BASE_URL` (default `https://github.com/ipa-big/ansible-ssh/releases`); URLs are `$BASE/latest/download/<asset>` and `$BASE/download/<tag>/<asset>`.

Behaviour (spec "install.sh"), in order:
1. Parse args; unknown arg → usage on stderr, exit 2. `--version 0.2.0` is normalised to `v0.2.0`.
2. Resolve install dir (Global Constraints). If `HOME` is unset and not root and no `--prefix` → `error: HOME is not set; use --prefix`, exit 1.
3. `--uninstall`: remove `$DIR/ansible-ssh` if present, print `removed $DIR/ansible-ssh` (or `ansible-ssh is not installed in $DIR`), exit 0.
4. Check `python3` exists and `python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))'` succeeds; else `error: python3 >= 3.8 is required`, exit 1. Check `sha256sum` and one of `curl`/`wget`; else error naming the missing tool, exit 1.
5. `mktemp -d`, `trap` removes it on exit. Download both assets into it (`curl -fsSL -o` / `wget -q -O`); failure → `error: download failed: <url>` (for `--version`: also `(does release <tag> exist?)`), exit 1.
6. `(cd "$tmp" && sha256sum -c ansible-ssh.pyz.sha256 >/dev/null)`; failure → `error: checksum mismatch, nothing installed`, exit 1.
7. `mkdir -p "$DIR"` (failure → `error: cannot create $DIR`, exit 1); `chmod 0755` the download; copy it to `$DIR/.ansible-ssh.tmp.$$` then `mv -f` over `$DIR/ansible-ssh` (failure → error, remove the temp copy, exit 1).
8. Print `installed <output of "$DIR/ansible-ssh" --version> to $DIR/ansible-ssh`.
9. Warnings on stderr (exit stays 0): `$DIR` not in `PATH` → `warning: $DIR is not on your PATH; add: export PATH="$DIR:$PATH"`; missing `ssh` / `ansible-inventory` → `warning: <tool> not found; ansible-ssh needs it at run time`.

- [ ] **Step 1: Write failing tests** in `tests/test_install_sh.py`. Module-level `pytestmark = pytest.mark.skipif(shutil.which("sh") is None or os.name != "posix", ...)`. A fixture builds a pyz with `build()` into `tmp_path/"rel"` laid out as `latest/download/*` and `download/v0.1.0/*`, and a helper `run(*args, env_extra=None, prefix=...)` runs `sh install.sh ...` with `ANSIBLE_SSH_BASE_URL=file://<rel>`, `HOME=<tmp home>`, and a `PATH` that keeps the system tools.

```python
def test_install_latest(rel, run):        # rc 0; <home>/.local/bin/ansible-ssh exists, mode 0o755; stdout has "installed ansible-ssh 0.1.0 to"
def test_reinstall_updates(rel, run):     # install twice -> rc 0 both; still one file, no ".ansible-ssh.tmp" leftovers
def test_install_tag(rel, run):           # --version v0.1.0 -> rc 0
def test_install_tag_without_v(rel, run): # --version 0.1.0 -> rc 0                       (Review Focus 3)
def test_unknown_tag(rel, run):           # --version v9.9.9 -> rc 1; stderr "download failed" and "does release v9.9.9 exist?"
def test_checksum_mismatch_keeps_old(rel, run):  # install; corrupt rel pyz; reinstall -> rc 1, "checksum mismatch"; installed file bytes unchanged  (Review Focus 2)
def test_prefix(rel, run, tmp_path):      # --prefix <tmp>/opt/bin -> file there, created dir
def test_prefix_not_writable(rel, run, tmp_path):  # prefix under a chmod 0o500 dir -> rc 1, "cannot create" or "cannot install"; no partial file   (Review Focus 5; skip if root)
def test_no_home(rel, run):               # HOME removed from env -> rc 1, "HOME is not set"           (Review Focus 5)
def test_path_warning(rel, run):          # default PATH without the install dir -> stderr has 'warning: ' + dir + ' is not on your PATH'
def test_no_path_warning_when_on_path(rel, run):  # PATH includes the dir -> no such warning
def test_uninstall(rel, run):             # install then --uninstall -> file gone, "removed"; second --uninstall -> rc 0 "not installed"
def test_unknown_arg(run):                # --bogus -> rc 2, "usage" on stderr
def test_old_python(rel, run, tmp_path):  # PATH with a fake python3 that exits 1 for the version check -> rc 1 "python3 >= 3.8 is required"
```

- [ ] **Step 2: Run** the tests on Linux (see Verification note) — Expected: FAIL (`install.sh` missing).
- [ ] **Step 3: Implement** `install.sh` per the behaviour list. `set -eu`; no bashisms.
- [ ] **Step 4: Run** the tests on Linux — Expected: all PASS. Run `shellcheck install.sh` if available — Expected: no findings.
- [ ] **Step 5: Commit** `feat: install.sh installs, updates and uninstalls release builds`

**Verification note:** on the Windows dev machine these tests are skipped. Run them in the WSL Ubuntu distro, which has no pytest: `pip install --target <scratch>/pydeps pytest` on Windows, then in WSL `PYTHONPATH=<pydeps> python3 -m pytest tests/test_install_sh.py -q` from the repo's `/mnt/c/...` path. CI runs them on Ubuntu too.

---

### Task 4: GitHub Actions workflows and README

**Files:**
- Create: `.github/workflows/ci.yml`, `.github/workflows/release.yml`
- Modify: `README.md`
- Test: `tests/test_workflows.py`

**Interfaces:**
- Consumes: `scripts/release_tools.py` CLI (`check`, `notes`, `version`), `scripts/build_pyz.py` CLI, `install.sh`.

`ci.yml`: on `push` and `pull_request`. Job `test`: matrix `include: [{python: "3.8", os: ubuntu-22.04}, {python: "3.12", os: ubuntu-latest}]` (3.8 isn't available on ubuntu-24.04 runners); `actions/checkout@v4`, `actions/setup-python@v5`, `pip install pytest`, `python -m pytest -q`. Job `shellcheck`: `ubuntu-latest`, `shellcheck install.sh` (preinstalled on GitHub runners).

`release.yml`: on `push: tags: ["v*"]`; `permissions: contents: write`; one job on `ubuntu-latest`:
1. checkout, setup-python 3.12, `pip install pytest`, `python -m pytest -q`.
2. `python scripts/release_tools.py check "$GITHUB_REF_NAME"`.
3. `python scripts/release_tools.py notes "${GITHUB_REF_NAME#v}" > notes.md`.
4. `python scripts/build_pyz.py --out dist`; `test "$(python3 dist/ansible-ssh.pyz --version)" = "ansible-ssh ${GITHUB_REF_NAME#v}"`; `(cd dist && sha256sum -c ansible-ssh.pyz.sha256)`.
5. `gh release create "$GITHUB_REF_NAME" dist/ansible-ssh.pyz dist/ansible-ssh.pyz.sha256 --title "$GITHUB_REF_NAME" --notes-file notes.md` with `GH_TOKEN: ${{ github.token }}`.

- [ ] **Step 1: Write failing tests** in `tests/test_workflows.py` (plain text checks; no YAML dependency):

```python
def test_ci_runs_tests_and_shellcheck():   # ci.yml contains "python -m pytest", "shellcheck install.sh", '"3.8"', "ubuntu-22.04", '"3.12"'
def test_release_on_tags_only():           # release.yml contains 'tags: ["v*"]' (or "- 'v*'") and "contents: write"
def test_release_steps_in_order():         # indexes of "python -m pytest", "release_tools.py check", "build_pyz.py", "--version", "gh release create" strictly increase
def test_release_uploads_both_assets():    # "dist/ansible-ssh.pyz dist/ansible-ssh.pyz.sha256" in release.yml
def test_readme_install_one_liner():       # README has "curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh", "--version", "--uninstall", "## Releasing"
```

- [ ] **Step 2: Run** `python -m pytest tests/test_workflows.py -q` — Expected: FAIL (files missing).
- [ ] **Step 3: Write** both workflows; rewrite the README "Install" section (one-liner, `--version`, `--prefix`, `--uninstall`, requirements: `python3` ≥ 3.8, `curl`/`wget`, `sha256sum`; `ssh` and Ansible at run time; `pipx install .` kept as the from-source option) and add "## Releasing" (update `__version__` + `CHANGELOG.md`, commit, `git tag vX.Y.Z && git push origin vX.Y.Z`; what the workflow checks).
- [ ] **Step 4: Run** `python -m pytest -q` — Expected: all PASS. If `python -c "import yaml"` works, also load both workflow files with `yaml.safe_load` — Expected: no error.
- [ ] **Step 5: Commit** `ci: test workflow and tag-triggered release workflow; README install and release docs`
