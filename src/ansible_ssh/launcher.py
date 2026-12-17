"""Start ssh: exec it directly, or, when a password file is involved, run it as a child so the
private temp dir with the password can be removed when the session ends."""

import os
import shutil
import signal
import subprocess
import sys
from typing import Optional

from .askpass import Launch


def _write_files(launch: Launch) -> None:
    for path, (content, mode) in launch.files.items():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(fd, "wb" if isinstance(content, bytes) else "w") as fh:
            fh.write(content)


def _cannot_run(launch: Launch, exc: OSError) -> int:
    print(f"error: cannot run {launch.argv[0]}: {exc.strerror or exc}", file=sys.stderr)
    return 2


def run_launch(launch: Launch, workdir: Optional[str]) -> int:
    if not launch.files:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        sys.stdout.flush()
        sys.stderr.flush()
        try:
            os.execvpe(launch.argv[0], launch.argv, launch.env)
        except OSError as exc:
            return _cannot_run(launch, exc)
        return 0  # not reached

    # Ctrl-C, a closed terminal (SIGHUP) or SIGTERM are for ssh to handle. A no-op handler (not
    # SIG_IGN, which ssh would inherit) keeps this parent alive until ssh exits so it can clean up;
    # caught handlers reset to default in the child on exec.
    def _wait_for_ssh(signum, frame):
        pass

    names = ("SIGINT", "SIGTERM", "SIGHUP")
    previous = {
        sig: signal.signal(sig, _wait_for_ssh) for sig in (getattr(signal, n, None) for n in names) if sig
    }
    try:
        _write_files(launch)
        rc = subprocess.call(launch.argv, env=launch.env)
    except OSError as exc:
        return _cannot_run(launch, exc)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
    return 128 - rc if rc < 0 else rc
