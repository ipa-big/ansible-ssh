"""ansible-ssh command line: resolve an inventory target and exec ssh."""

import argparse
import os
import sys
import tempfile
from typing import List, Optional

from . import __version__
from .askpass import prepare_launch
from .errors import AnsibleSshError
from .inventory import load_inventory
from .launcher import run_launch
from .sshcmd import build_ssh, format_command
from .target import parse_target, resolve

DEFAULT_INVENTORY = "inventory.yml"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ansible-ssh",
        description="SSH into a host from an Ansible inventory, by host name or GROUP[INDEX].",
    )
    parser.add_argument(
        "-i", "--inventory", default=DEFAULT_INVENTORY, help=f"inventory file (default: ./{DEFAULT_INVENTORY})"
    )
    parser.add_argument(
        "--print", dest="print_only", action="store_true", help="print the ssh command instead of connecting"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("target", help="host name, group name, or GROUP[INDEX] (a bare group means index 0)")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        inventory = load_inventory(args.inventory)
        resolution = resolve(inventory, parse_target(args.target))
        if resolution.assumed_index:
            print(
                f"info: no index given, connecting to first member of group "
                f"'{resolution.group}': {resolution.host}",
                file=sys.stderr,
            )
        cmd = build_ssh(resolution.host, inventory.vars_for(resolution.host))
    except AnsibleSshError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.print_only:
        print(format_command(cmd.argv))
        if cmd.password:
            print("# password fallback: <redacted>")
        return 0

    # Private (0700) dir for the password file and askpass wrapper; removed when ssh exits.
    workdir = tempfile.mkdtemp(prefix="ansible-ssh-") if cmd.password else None
    launch = prepare_launch(cmd, os.environ, workdir)
    if launch.note:
        print(launch.note, file=sys.stderr)
    return run_launch(launch, workdir)
