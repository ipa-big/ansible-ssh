"""Password fallback: answer ssh's password prompt via SSH_ASKPASS, or use sshpass."""

import getpass
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple

from .sshcmd import SshCommand

PASSWORD_ENV = "ANSIBLE_SSH_PASSWORD"
IDENTITY_ENV = "ANSIBLE_SSH_ASKPASS_IDENTITY"
MIN_ASKPASS_FORCE = (8, 4)
FALLBACK_NOTE = "note: cannot pass the password automatically (needs OpenSSH >= 8.4 or sshpass); ssh will prompt"

_VERSION_RE = re.compile(r"OpenSSH_(\d+)\.(\d+)")


@dataclass(frozen=True)
class Launch:
    argv: List[str]
    env: Dict[str, str]
    note: Optional[str]


def askpass_answer(prompt: str, identity: str, password: str) -> Optional[str]:
    """Answer only password prompts that name the target, e.g. "user@host's password: " or
    "(user@host) Password: ". The jump host's prompts name a different user@host.
    Case-insensitive, because ssh lower-cases the host name in its prompts."""
    if not identity or "password" not in prompt.lower():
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


def run_askpass(argv: List[str], env: Mapping[str, str]) -> int:
    """SSH_ASKPASS entry point. Answers the target's password prompt; with SSH_ASKPASS_REQUIRE=force
    every other prompt (host keys, passphrases, the jump host, OTP) is passed to the terminal."""
    prompt = argv[1] if len(argv) > 1 else ""
    hint = env.get("SSH_ASKPASS_PROMPT", "")
    if hint == "none":  # notification only, no answer expected
        show_tty(prompt)
        return 0
    answer = askpass_answer(prompt, env.get(IDENTITY_ENV, ""), env.get(PASSWORD_ENV, ""))
    if answer is None and prompt:
        answer = ask_tty(prompt, _wants_echo(prompt, hint))
    if answer is None:
        return 1
    sys.stdout.write(answer + "\n")
    sys.stdout.flush()
    return 0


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


def _is_executable(path: Optional[str]) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def prepare_launch(cmd: SshCommand, self_exe: Optional[str], base_env: Mapping[str, str]) -> Launch:
    env = dict(base_env)
    if cmd.password is None:
        return Launch(list(cmd.argv), env, None)

    version = openssh_version()
    if version is not None and version >= MIN_ASKPASS_FORCE and _is_executable(self_exe):
        env.update(
            {
                "SSH_ASKPASS": str(self_exe),
                "SSH_ASKPASS_REQUIRE": "force",
                PASSWORD_ENV: cmd.password,
                IDENTITY_ENV: ssh_identity(cmd),
            }
        )
        return Launch(list(cmd.argv), env, None)

    if shutil.which("sshpass"):
        env["SSHPASS"] = cmd.password
        # -P: only answer the target's own prompt, never the jump host's.
        return Launch(["sshpass", "-P", ssh_identity(cmd), "-e", *cmd.argv], env, None)

    return Launch(list(cmd.argv), env, FALLBACK_NOTE)
