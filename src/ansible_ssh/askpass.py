"""Password fallback: answer ssh's password prompt via SSH_ASKPASS, or use sshpass."""

import getpass
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from dataclasses import field
from typing import Dict, List, Mapping, Optional, Tuple, Union

from .sshcmd import SshCommand

PASSWORD_FILE_ENV = "ANSIBLE_SSH_PASSWORD_FILE"
IDENTITY_ENV = "ANSIBLE_SSH_ASKPASS_IDENTITY"
MIN_ASKPASS_FORCE = (8, 4)
FALLBACK_NOTE = "note: cannot pass the password automatically (needs OpenSSH >= 8.4 or sshpass); ssh will prompt"

_VERSION_RE = re.compile(r"OpenSSH_(\d+)\.(\d+)")


@dataclass(frozen=True)
class Launch:
    argv: List[str]
    env: Dict[str, str]
    note: Optional[str]
    # path -> (content, mode): files to create before ssh starts and remove after it exits.
    files: Dict[str, Tuple[Union[str, bytes], int]] = field(default_factory=dict)


def askpass_answer(prompt: str, identity: str, password: str) -> Optional[str]:
    """Answer only password prompts that name the target, e.g. "user@host's password: " or
    "(user@host) Password: ". The jump host's prompts name a different user@host.
    Case-insensitive, because ssh lower-cases the host name in its prompts."""
    if not identity or not password or "password" not in prompt.lower():
        return None
    ident = re.escape(identity)
    if re.search(rf"(?:^|\s){ident}'s password", prompt, re.IGNORECASE) or re.search(
        rf"\({ident}\)", prompt, re.IGNORECASE
    ):
        return password
    return None


def _wants_echo(prompt: str, hint: str) -> bool:
    return hint == "confirm" or "(yes/no" in prompt


def ask_tty(prompt: str, echo: bool) -> Optional[str]:
    """Ask the user on the controlling terminal; None if there is none."""
    try:
        import termios

        with open("/dev/tty", "r+") as tty:
            fd = tty.fileno()
            old = termios.tcgetattr(fd)
            if not echo:
                new = termios.tcgetattr(fd)
                new[3] &= ~termios.ECHO
                termios.tcsetattr(fd, termios.TCSAFLUSH, new)
            try:
                tty.write(prompt)
                tty.flush()
                line = tty.readline()
            finally:
                termios.tcsetattr(fd, termios.TCSAFLUSH, old)
                if not echo:
                    tty.write("\n")
                    tty.flush()
    except (OSError, ImportError):
        return None
    return line.rstrip("\n") if line else None


def show_tty(message: str) -> None:
    try:
        with open("/dev/tty", "w") as tty:
            tty.write(message.rstrip("\n") + "\n")
    except OSError:
        pass


def _read_password(path: str) -> str:
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return ""


def run_askpass(argv: List[str], env: Mapping[str, str]) -> int:
    """SSH_ASKPASS entry point. Answers the target's password prompt; with SSH_ASKPASS_REQUIRE=force
    every other prompt (host keys, passphrases, the jump host, OTP) is passed to the terminal."""
    prompt = argv[1] if len(argv) > 1 else ""
    hint = env.get("SSH_ASKPASS_PROMPT", "")
    if hint == "none":  # notification only, no answer expected
        show_tty(prompt)
        return 0
    answer = askpass_answer(prompt, env.get(IDENTITY_ENV, ""), _read_password(env.get(PASSWORD_FILE_ENV, "")))
    if answer is None and prompt:
        answer = ask_tty(prompt, _wants_echo(prompt, hint))
    if answer is None:
        return 1
    sys.stdout.write(answer + "\n")
    sys.stdout.flush()
    return 0


def main() -> int:
    """Entry point of the SSH_ASKPASS wrapper script."""
    return run_askpass(sys.argv, os.environ)


def askpass_script(python: str, package_parent: str) -> str:
    """A /bin/sh SSH_ASKPASS wrapper that runs this helper with the current interpreter.
    Works whether ansible-ssh runs as a console script or as `python -m ansible_ssh`."""
    snippet = (
        f"import sys; sys.path.insert(0, {package_parent!r}); "
        "from ansible_ssh.askpass import main; sys.exit(main())"
    )
    return f'#!/bin/sh\nexec {shlex.quote(python)} -c {shlex.quote(snippet)} "$@"\n'


def openssh_version() -> Optional[Tuple[int, int]]:
    try:
        result = subprocess.run(["ssh", "-V"], capture_output=True, text=True)
    except OSError:
        return None
    match = _VERSION_RE.search((result.stderr or "") + (result.stdout or ""))
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def ssh_identity(cmd: SshCommand) -> str:
    """user@host as ssh will print it in password prompts, after ~/.ssh/config is applied."""
    user: Optional[str] = None
    hostname: Optional[str] = None
    try:
        result = subprocess.run(["ssh", "-G", *cmd.argv[1:]], capture_output=True, text=True)
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                key, _, value = line.partition(" ")
                if key == "user":
                    user = value.strip()
                elif key == "hostname":
                    hostname = value.strip()
    except OSError:
        pass
    return f"{user or cmd.user or getpass.getuser()}@{hostname or cmd.address}"


def _package_parent() -> str:
    """The sys.path entry this package was imported from: a directory, or the .pyz archive."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def prepare_launch(cmd: SshCommand, base_env: Mapping[str, str], workdir: Optional[str]) -> Launch:
    """Decide how ssh gets the password. The password itself only goes into a 0600 file in
    `workdir` (a private temp dir), never into argv or the environment."""
    env = dict(base_env)
    if cmd.password is None or workdir is None:
        return Launch(list(cmd.argv), env, None)

    password_file = os.path.join(workdir, "password")
    version = openssh_version()
    if version is not None and version >= MIN_ASKPASS_FORCE:
        helper = os.path.join(workdir, "askpass")
        package_parent = _package_parent()
        extra: Dict[str, Tuple[Union[str, bytes], int]] = {}
        if os.path.isfile(package_parent):
            # Running from the zipapp: give the helper its own copy, so an update installed
            # while this session is open can't change the code that answers its prompts.
            with open(package_parent, "rb") as fh:
                archive = fh.read()
            package_parent = os.path.join(workdir, "ansible-ssh.pyz")
            extra[package_parent] = (archive, 0o600)
        env.update(
            {
                "SSH_ASKPASS": helper,
                "SSH_ASKPASS_REQUIRE": "force",
                PASSWORD_FILE_ENV: password_file,
                IDENTITY_ENV: ssh_identity(cmd),
            }
        )
        files = {
            password_file: (cmd.password, 0o600),
            helper: (askpass_script(sys.executable, package_parent), 0o700),
            **extra,
        }
        return Launch(list(cmd.argv), env, None, files)

    if shutil.which("sshpass"):
        # -P: only answer the target's own prompt, never the jump host's.
        argv = ["sshpass", "-P", ssh_identity(cmd), "-f", password_file, *cmd.argv]
        return Launch(argv, env, None, {password_file: (cmd.password, 0o600)})

    return Launch(list(cmd.argv), env, FALLBACK_NOTE)
