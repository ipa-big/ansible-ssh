"""Turn a host's inventory variables into an ssh command line."""

import os
import shlex
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .errors import AnsibleSshError

SUPPORTED_CONNECTIONS = {"ssh", "smart", "paramiko"}
# Same set as Ansible's module_utils.parsing.convert_bool.BOOLEANS_FALSE.
FALSE_STRINGS = {"n", "no", "false", "f", "off", "0", "0.0"}


@dataclass(frozen=True)
class SshCommand:
    argv: List[str]
    address: str
    user: Optional[str]
    password: Optional[str]


def is_false(value: object) -> bool:
    if isinstance(value, bool):
        return value is False
    if isinstance(value, (int, float)):
        return value == 0
    return isinstance(value, str) and value.strip().lower() in FALSE_STRINGS


def _check_rendered(host: str, name: str, value: object) -> None:
    # ansible-inventory --list does not render Jinja; a template would be used as literal text.
    if isinstance(value, str) and ("{{" in value or "{%" in value):
        raise AnsibleSshError(
            f"{name} for host '{host}' contains an unrendered template; "
            "ansible-ssh cannot evaluate Jinja, set a literal value in the inventory"
        )


def _first(hostvars: Dict[str, object], host: str, *names: str) -> Optional[object]:
    for name in names:
        value = hostvars.get(name)
        if value is not None and value != "":
            _check_rendered(host, name, value)
            return value
    return None


def format_command(argv: Sequence[str]) -> str:
    return " ".join(shlex.quote(a) for a in argv)


def build_ssh(host: str, hostvars: Dict[str, object]) -> SshCommand:
    connection = _first(hostvars, host, "ansible_connection")
    if connection is not None and str(connection) not in SUPPORTED_CONNECTIONS:
        raise AnsibleSshError(f"host '{host}' uses ansible_connection={connection}; only ssh is supported")

    address = str(_first(hostvars, host, "ansible_host", "ansible_ssh_host") or host)
    user = _first(hostvars, host, "ansible_user", "ansible_ssh_user")
    port = _first(hostvars, host, "ansible_port", "ansible_ssh_port")
    key = _first(hostvars, host, "ansible_ssh_private_key_file", "ansible_private_key_file")
    checking = _first(hostvars, host, "ansible_ssh_host_key_checking", "ansible_host_key_checking")
    password = _first(hostvars, host, "ansible_password", "ansible_ssh_pass")

    if isinstance(password, dict):
        print(f"warning: password for '{host}' is vault-encrypted; password fallback disabled", file=sys.stderr)
        password = None

    # No PreferredAuthentications: ssh's default order already tries keys before passwords,
    # and forcing it would override the inventory's and the user's ssh config.
    argv = ["ssh"]
    if checking is not None and is_false(checking):
        argv += ["-o", "StrictHostKeyChecking=no"]
    if port is not None:
        argv += ["-p", str(port)]
    if key is not None:
        argv += ["-i", os.path.expanduser(str(key))]
    if user is not None:
        argv += ["-l", str(user)]
    for name in ("ansible_ssh_common_args", "ansible_ssh_extra_args"):
        extra = _first(hostvars, host, name)
        if extra:
            argv += shlex.split(str(extra))
    argv.append(address)

    return SshCommand(
        argv=argv,
        address=address,
        user=str(user) if user is not None else None,
        password=str(password) if password is not None else None,
    )
