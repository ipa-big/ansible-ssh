import os
import shutil
import stat
import subprocess

import pytest

from build_pyz import build
from conftest import REPO, VERSION

TAG = f"v{VERSION}"

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("sh") is None or shutil.which("curl") is None,
    reason="install.sh tests need a POSIX sh and curl",
)

INSTALL_SH = os.path.join(REPO, "install.sh")


@pytest.fixture
def rel(tmp_path):
    pyz, sha = build(str(tmp_path / "build"), os.path.join(REPO, "src"))
    root = tmp_path / "rel"
    for sub in ("latest/download", f"download/{TAG}"):
        d = root / sub
        d.mkdir(parents=True)
        shutil.copy(pyz, str(d))
        shutil.copy(sha, str(d))
    return root


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


@pytest.fixture
def run(rel, home):
    def _run(*args, env=None, drop=(), path_prefix=None):
        e = dict(os.environ)
        e.update({"HOME": str(home), "ANSIBLE_SSH_BASE_URL": f"file://{rel}"})
        e["PATH"] = os.environ["PATH"] if path_prefix is None else f"{path_prefix}:{os.environ['PATH']}"
        e.update(env or {})
        for key in drop:
            e.pop(key, None)
        return subprocess.run(["sh", INSTALL_SH, *args], env=e, capture_output=True, text=True)

    return _run


def _installed(home):
    return home / ".local" / "bin" / "ansible-ssh"


def test_install_latest(run, home):
    out = run()
    assert out.returncode == 0, out.stderr
    target = _installed(home)
    assert stat.S_IMODE(target.stat().st_mode) == 0o755
    assert f"installed ansible-ssh {VERSION} to {target}" in out.stdout


def test_reinstall_updates(run, home):
    assert run().returncode == 0
    out = run()
    assert out.returncode == 0, out.stderr
    assert sorted(p.name for p in _installed(home).parent.iterdir()) == ["ansible-ssh"]


def test_install_tag(run):
    out = run("--version", TAG)
    assert out.returncode == 0, out.stderr


def test_install_tag_without_v(run):  # Review Focus 3
    out = run("--version", VERSION)
    assert out.returncode == 0, out.stderr


def test_unknown_tag(run, home):
    out = run("--version", "v9.9.9")
    assert out.returncode == 1
    assert "download failed" in out.stderr and "does release v9.9.9 exist?" in out.stderr
    assert "curl:" in out.stderr  # final review: show the downloader's reason (proxy, TLS, DNS)
    assert not _installed(home).exists()


def test_checksum_mismatch_keeps_old(run, rel, home):  # Review Focus 2
    assert run().returncode == 0
    before = _installed(home).read_bytes()
    with open(str(rel / "latest" / "download" / "ansible-ssh.pyz"), "ab") as fh:
        fh.write(b"tampered")
    out = run()
    assert out.returncode == 1 and "checksum mismatch" in out.stderr
    assert _installed(home).read_bytes() == before


def test_prefix(run, tmp_path):
    prefix = tmp_path / "opt" / "bin"
    out = run("--prefix", str(prefix))
    assert out.returncode == 0, out.stderr
    assert (prefix / "ansible-ssh").exists()


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can write anywhere")
def test_prefix_not_writable(run, tmp_path):  # Review Focus 5
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        out = run("--prefix", str(locked / "bin"))
        assert out.returncode == 1
        assert "cannot create" in out.stderr
        assert not (locked / "bin").exists()
        out = run("--prefix", str(locked))
        assert out.returncode == 1 and "cannot install" in out.stderr
        assert list(locked.iterdir()) == []
    finally:
        locked.chmod(0o700)


def test_no_home(run):  # Review Focus 5
    out = run(drop=("HOME",))
    assert out.returncode == 1 and "HOME is not set" in out.stderr


def test_path_warning(run, home):
    out = run()
    assert f"warning: {_installed(home).parent} is not on your PATH" in out.stderr


def test_no_path_warning_when_on_path(run, home):
    out = run(path_prefix=str(_installed(home).parent))
    assert out.returncode == 0 and "is not on your PATH" not in out.stderr


def test_uninstall(run, home):
    assert run().returncode == 0
    out = run("--uninstall")
    assert out.returncode == 0 and "removed" in out.stdout and not _installed(home).exists()
    again = run("--uninstall")
    assert again.returncode == 0 and "not installed" in again.stdout


def test_unknown_arg(run):
    out = run("--bogus")
    assert out.returncode == 2 and "usage" in out.stderr.lower()


def test_help(run):
    out = run("--help")
    assert out.returncode == 0 and "--version" in out.stdout and "--uninstall" in out.stdout


def test_old_python(run, tmp_path):
    fake = tmp_path / "fakebin"
    fake.mkdir()
    py = fake / "python3"
    py.write_text("#!/bin/sh\nexit 1\n")
    py.chmod(0o755)
    out = run(path_prefix=str(fake))
    assert out.returncode == 1 and "python3 >= 3.8 is required" in out.stderr


def test_installed_but_not_runnable(run, tmp_path, home):  # final review: no silent failure
    fake = tmp_path / "fakebin"
    fake.mkdir()
    py = fake / "python3"
    # passes the installer's version check (python3 -c ...) but can't run the program
    py.write_text('#!/bin/sh\n[ "$1" = "-c" ] && exit 0\nexit 1\n')
    py.chmod(0o755)
    out = run(path_prefix=str(fake))
    assert out.returncode == 1
    assert f"installed to {_installed(home)}, but it does not run" in out.stderr


def _path_without(tmp_path, *missing):
    """A PATH dir with links to every system tool except `missing`."""
    d = tmp_path / ("path-without-" + "-".join(missing))
    d.mkdir()
    for src_dir in ("/usr/local/bin", "/usr/bin", "/bin"):
        if not os.path.isdir(src_dir):
            continue
        for name in os.listdir(src_dir):
            link = d / name
            if name in missing or link.exists() or os.path.islink(str(link)):
                continue
            os.symlink(os.path.join(src_dir, name), str(link))
    return str(d)


@pytest.mark.skipif(shutil.which("shasum") is None, reason="needs shasum")
def test_checksum_with_shasum(run, tmp_path, rel, home):  # deferred minor: no sha256sum (macOS)
    path = _path_without(tmp_path, "sha256sum")
    out = run(env={"PATH": path})
    assert out.returncode == 0, out.stderr
    with open(str(rel / "latest" / "download" / "ansible-ssh.pyz"), "ab") as fh:
        fh.write(b"tampered")
    out = run(env={"PATH": path})
    assert out.returncode == 1 and "checksum mismatch" in out.stderr


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")
def test_checksum_with_openssl(run, tmp_path, rel):
    path = _path_without(tmp_path, "sha256sum", "shasum")
    out = run(env={"PATH": path})
    assert out.returncode == 0, out.stderr
    with open(str(rel / "latest" / "download" / "ansible-ssh.pyz"), "ab") as fh:
        fh.write(b"tampered")
    out = run(env={"PATH": path})
    assert out.returncode == 1 and "checksum mismatch" in out.stderr


def test_no_checksum_tool(run, tmp_path):
    out = run(env={"PATH": _path_without(tmp_path, "sha256sum", "shasum", "openssl")})
    assert out.returncode == 1 and "sha256sum, shasum or openssl is required" in out.stderr


def test_replacing_symlink_warns(run, tmp_path, home):  # deferred minor: earlier pipx install
    pipx_bin = tmp_path / "pipx-venv" / "bin"
    pipx_bin.mkdir(parents=True)
    real = pipx_bin / "ansible-ssh"
    real.write_text("#!/bin/sh\n")
    target = _installed(home)
    target.parent.mkdir(parents=True)
    os.symlink(str(real), str(target))
    out = run()
    assert out.returncode == 0, out.stderr
    assert f"warning: replaced symlink {target} -> {real}" in out.stderr
    assert "pipx uninstall ansible-ssh" in out.stderr
    assert not os.path.islink(str(target)) and real.read_text() == "#!/bin/sh\n"
