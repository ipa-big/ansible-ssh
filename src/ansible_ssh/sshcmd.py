"""Turn a host's inventory variables into an ssh command line."""

import os
import shlex
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .errors import AnsibleSshError

PREFERRED_AUTH = "PreferredAuthentications=publickey,keyboard-interactive,password"
SUPPORTED_CONNECTIONS = {"ssh", "smart", "paramiko"}
FALSE_STRINGS = {"false", "no", "0", "off", "n"}


@dataclass(frozen=True)
class SshCommand:
    argv: List[str]
    address: str
    user: Optional[str]
    password: Optional[str]


def is_false(value: object) -> bool:
    if value is False:
        return True
    return isinstance(value, str) and value.strip().lower() in FALSE_STRINGS


def _first(hostvars: Dict[str, object], *names: str) -> Optional[object]:
    for name in names:
        value = hostvars.get(name)
        if value is not None and value != "":
            return value
    return None


def format_command(argv: Sequence[str]) -> str:
    return " ".join(shlex.quote(a) for a in argv)


def build_ssh(host: str, hostvars: Dict[str, object]) -> SshCommand:
    connection = _first(hostvars, "ansible_connection")
    if connection is not None and str(connection) not in SUPPORTED_CONNECTIONS:
        raise AnsibleSshError(f"host '{host}' uses ansible_connection={connection}; only ssh is supported")

    address = str(_first(hostvars, "ansible_host", "ansible_ssh_host") or host)
    user = _first(hostvars, "ansible_user", "ansible_ssh_user")
    port = _first(hostvars, "ansible_port", "ansible_ssh_port")
    key = _first(hostvars, "ansible_ssh_private_key_file", "ansible_private_key_file")
    checking = _first(hostvars, "ansible_ssh_host_key_checking", "ansible_host_key_checking")
    password = _first(hostvars, "ansible_password", "ansible_ssh_pass")

    if isinstance(password, dict):
        print(f"warning: password for '{host}' is vault-encrypted; password fallback disabled", file=sys.stderr)
        password = None

    argv = ["ssh", "-o", PREFERRED_AUTH]
    if checking is not None and is_false(checking):
        argv += ["-o", "StrictHostKeyChecking=no"]
    if port is not None:
        argv += ["-p", str(port)]
    if key is not None:
        argv += ["-i", os.path.expanduser(str(key))]
    if user is not None:
        argv += ["-l", str(user)]
    for name in ("ansible_ssh_common_args", "ansible_ssh_extra_args"):
        extra = hostvars.get(name)
        if extra:
            argv += shlex.split(str(extra))
    argv.append(address)

    return SshCommand(
        argv=argv,
        address=address,
        user=str(user) if user is not None else None,
        password=str(password) if password is not None else None,
    )
