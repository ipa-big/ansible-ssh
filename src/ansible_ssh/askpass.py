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
    "(user@host) Password: ". The jump host's prompts name a different user@host."""
    if "password" not in prompt.lower():
        return None
    ident = re.escape(identity)
    if re.search(rf"(?:^|\s){ident}'s password", prompt) or re.search(rf"\({ident}\)", prompt):
        return password
    return None


def run_askpass(argv: List[str], env: Mapping[str, str]) -> int:
    prompt = argv[1] if len(argv) > 1 else ""
    answer = askpass_answer(prompt, env.get(IDENTITY_ENV, ""), env.get(PASSWORD_ENV, ""))
    if answer is None or not prompt:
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
                IDENTITY_ENV: f"{cmd.user or getpass.getuser()}@{cmd.address}",
            }
        )
        return Launch(list(cmd.argv), env, None)

    if shutil.which("sshpass"):
        env["SSHPASS"] = cmd.password
        return Launch(["sshpass", "-e", *cmd.argv], env, None)

    return Launch(list(cmd.argv), env, FALLBACK_NOTE)
