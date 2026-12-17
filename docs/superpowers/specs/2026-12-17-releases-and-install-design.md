# ansible-ssh — versioning, releases and install script

Date: 2026-12-17
Status: approved

## Intent

Teammates on Linux hosts should be able to install and update `ansible-ssh` with one command,
without cloning the repo or setting up pip/pipx. Each install should be a known, numbered
release. The repo is public on GitHub, and the hosts can reach it.

## Goals

- One place holds the version number; `ansible-ssh --version` shows it.
- Pushing a tag `vX.Y.Z` produces a GitHub Release with a single runnable file, but only if the
  tests pass and the tag matches the version in the code.
- One command installs the latest release (or a chosen one), and running it again updates it:
  `curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh`

## Non-goals

- PyPI, `.deb`/`.rpm` packages, Homebrew.
- Windows or macOS installs. (The tool targets Linux; nothing stops it running on macOS, but the
  installer isn't tested there.)
- Automatic update checks inside the tool.

## Anti-goals

- An install that silently ends up with a corrupted or wrong file: the installer verifies a
  checksum and fails loudly.
- A release whose `--version` doesn't match its tag.
- An installer that needs root, or that changes anything outside the install directory.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| A | Teammates run `pipx install git+https://github.com/ipa-big/ansible-ssh@vX.Y.Z`; no build pipeline. | Almost nothing to build, but every host needs pipx, and there's no "latest" shortcut. |
| **B (chosen)** | GitHub Actions builds a single-file `ansible-ssh.pyz` on each tag and attaches it to a GitHub Release; `install.sh` downloads and installs it. | Needs only `python3`, which every Ansible host has. One command installs and updates. Costs a small CI workflow and a script. |
| C | Same pipeline as B, but ships a wheel that pip/pipx installs from the release. | Needs pip/pipx on every host like A, and has B's CI cost. |

The user chose **B**.

## Decided behaviour

### Versioning

- Semantic versioning, `MAJOR.MINOR.PATCH`. The first release is `v0.1.0`, the current code.
- The single source is `__version__` in `src/ansible_ssh/__init__.py`. `pyproject.toml` reads it
  (`dynamic = ["version"]`, `[tool.setuptools.dynamic] version = {attr = "ansible_ssh.__version__"}`).
- Release tags are `v` + the version, e.g. `v0.2.0`.
- *(My call)* A `CHANGELOG.md` with one section per version. The release workflow uses that
  version's section as the release notes; a tag with no changelog section fails the release.
- *(My call)* Release steps, documented in the README: update `__version__` and `CHANGELOG.md`,
  commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`.

### The release file

- `ansible-ssh.pyz`: a Python zipapp of `src/ansible_ssh`, with `#!/usr/bin/env python3` and
  `ansible_ssh.cli:main` as the entry point. Built with the standard library's `zipapp`, so the
  build has no dependencies.
- The askpass wrapper keeps working from a zipapp: the package's parent "directory" is then the
  `.pyz` itself, and putting that on `sys.path` imports from it. A test runs the built `.pyz`'s
  helper end to end.
- `ansible-ssh.pyz.sha256` next to it, in `sha256sum` format.

### CI (GitHub Actions)

- *(My call)* `ci.yml`: on pushes to `main` and on pull requests, run `pytest` on Ubuntu with Python 3.8 and
  3.12 (the oldest supported and a current one), and lint `install.sh` with `shellcheck`.
- `release.yml`: on a pushed tag `v*`:
  1. Run the tests.
  2. Fail unless the tag equals `v` + `__version__` and `CHANGELOG.md` has a section for it.
  3. Build `ansible-ssh.pyz` and its `.sha256`, then smoke-test them (`--version` prints the
     version).
  4. Create the GitHub Release for the tag with both files and the changelog section as notes.

### install.sh

```
curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh
curl -fsSL .../install.sh | sh -s -- --version v0.2.0
curl -fsSL .../install.sh | sh -s -- --uninstall
```

- POSIX `sh`; needs `curl` or `wget`, `python3` ≥ 3.8, and `sha256sum` (falls back to
  `shasum -a 256` or `openssl dgst -sha256`).
- Replacing an existing symlink (e.g. from `pipx install .`) prints a warning naming it.
- Install directory: `--prefix DIR` if given, else `/usr/local/bin` when run as root, else
  `~/.local/bin`. It creates the directory if missing and installs as `ansible-ssh` (mode 0755).
- Downloads from `https://github.com/ipa-big/ansible-ssh/releases/latest/download/…`, or
  `…/releases/download/<tag>/…` with `--version`. Verifies the checksum before replacing
  anything, then replaces the file in one move (atomic).
- Afterwards it runs `ansible-ssh --version` and reports what was installed and where.
- Warnings that don't stop the install:
  - the install directory isn't on `PATH` (it prints the line to add);
  - `ssh` or `ansible-inventory` is missing (both are needed at run time, not to install).
- `--uninstall` removes the file from the same directory resolution.
- Errors stop the install with a message and a non-zero exit, leaving any existing install
  untouched: no python3 or python3 < 3.8, download failure, checksum mismatch, unknown version.

## Left to the builder

- Workflow details: action versions, caching, and how the changelog section is extracted (a
  small Python or awk step).
- A build script (`scripts/build_pyz.py`) that both CI and developers use, so local builds match
  releases.
- Tests for the installer: run `install.sh` against a local file server or `file://` URLs
  (e.g. an overridable base URL through an env var that isn't advertised), covering install,
  reinstall/update, `--version`, checksum mismatch, `--prefix`, `--uninstall`, and the PATH
  warning. These run in CI on Ubuntu.
- README: replace the "Install" section with the one-liner and its options, and add a
  "Releasing" section.
