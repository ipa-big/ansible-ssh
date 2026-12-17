"""Parse NAME / GROUP[INDEX] targets and resolve them to an inventory host."""

import re
from dataclasses import dataclass
from typing import List, Optional, Set

from .errors import AnsibleSshError
from .inventory import Inventory

_TARGET_RE = re.compile(r"^(?P<name>[^\[\]]+)(?:\[(?P<index>\d+)\])?$")


@dataclass(frozen=True)
class Target:
    name: str
    index: Optional[int]


@dataclass(frozen=True)
class Resolution:
    host: str
    group: Optional[str]
    assumed_index: bool


def parse_target(text: str) -> Target:
    match = _TARGET_RE.match(text)
    if not match:
        raise AnsibleSshError(f"invalid target '{text}': expected NAME or GROUP[INDEX]")
    index = match.group("index")
    return Target(match.group("name"), int(index) if index is not None else None)


def group_members(inv: Inventory, group: str) -> List[str]:
    """Hosts of a group then of its children (depth-first, listed order), first occurrence kept."""
    members: List[str] = []
    seen_hosts: Set[str] = set()
    visited: Set[str] = set()

    def walk(name: str) -> None:
        if name in visited or name not in inv.groups:
            return
        visited.add(name)
        node = inv.groups[name]
        for host in node.hosts:
            if host not in seen_hosts:
                seen_hosts.add(host)
                members.append(host)
        for child in node.children:
            walk(child)

    walk(group)
    return members


def _known_hosts(inv: Inventory) -> Set[str]:
    hosts = set(inv.hostvars)
    for group in inv.groups.values():
        hosts.update(group.hosts)
    return hosts


def _listing(members: List[str]) -> str:
    return "\n".join(f"  [{i}] {host}" for i, host in enumerate(members))


def resolve(inv: Inventory, target: Target) -> Resolution:
    name = target.name
    is_host = name in _known_hosts(inv)
    is_group = name in inv.groups

    if target.index is None and is_host:
        return Resolution(name, None, False)
    if not is_group:
        if is_host:
            raise AnsibleSshError(f"'{name}' is a host; indexes only apply to groups")
        groups = "\n".join(f"  {g}" for g in sorted(inv.groups))
        raise AnsibleSshError(f"no host or group named '{name}'; available groups:\n{groups}")

    members = group_members(inv, name)
    if not members:
        raise AnsibleSshError(f"group '{name}' has no hosts")
    index = 0 if target.index is None else target.index
    if index >= len(members):
        raise AnsibleSshError(
            f"index {index} out of range for group '{name}' ({len(members)} hosts):\n{_listing(members)}"
        )
    return Resolution(members[index], name, target.index is None)
