"""Load an Ansible inventory through `ansible-inventory --list`."""

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from .errors import AnsibleSshError

UNSAFE_KEY = "__ansible_unsafe"


def unwrap(value: object) -> object:
    """Replace {"__ansible_unsafe": x} wrappers with x, recursively. Vault dicts stay as they are."""
    if isinstance(value, dict):
        if len(value) == 1 and UNSAFE_KEY in value:
            return unwrap(value[UNSAFE_KEY])
        return {k: unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unwrap(v) for v in value]
    return value


@dataclass(frozen=True)
class Group:
    hosts: List[str] = field(default_factory=list)
    children: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class Inventory:
    groups: Dict[str, Group]
    hostvars: Dict[str, Dict[str, object]]

    def vars_for(self, host: str) -> Dict[str, object]:
        return dict(self.hostvars.get(host) or {})


def parse_inventory(data: dict) -> Inventory:
    groups = {}
    for name, body in data.items():
        if name == "_meta":
            continue
        body = body or {}
        groups[name] = Group(hosts=list(body.get("hosts") or []), children=list(body.get("children") or []))
    raw_hostvars = (data.get("_meta") or {}).get("hostvars") or {}
    hostvars = {host: unwrap(vars_ or {}) for host, vars_ in raw_hostvars.items()}
    return Inventory(groups=groups, hostvars=hostvars)


def run_ansible_inventory(path: str) -> Tuple[dict, str]:
    """Return (parsed --list JSON, ansible-inventory's stderr)."""
    cmd = ["ansible-inventory", "-i", path, "--list"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise AnsibleSshError("ansible-inventory failed:\n" + (result.stderr or "").strip())
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise AnsibleSshError("ansible-inventory output is not valid JSON:\n" + (result.stderr or "").strip()) from None
    if not isinstance(data, dict):
        raise AnsibleSshError("ansible-inventory output is not valid JSON: expected an object")
    return data, (result.stderr or "").strip()


def load_inventory(path: str) -> Inventory:
    if not os.path.exists(path):
        raise AnsibleSshError(f"inventory file not found: {path}")
    if shutil.which("ansible-inventory") is None:
        raise AnsibleSshError("ansible-inventory not found on PATH (is Ansible installed?)")
    data, stderr = run_ansible_inventory(path)
    inventory = parse_inventory(data)
    if not inventory.hostvars and not any(g.hosts for g in inventory.groups.values()):
        # ansible-inventory exits 0 even when no plugin could parse the file; its warnings say why.
        detail = f":\n{stderr}" if stderr else ""
        raise AnsibleSshError(f"inventory '{path}' contains no hosts{detail}")
    return inventory
