import copy
import os
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

from release_tools import read_version  # noqa: E402

VERSION = read_version()

PROXY = (
    '-o UserKnownHostsFile=/dev/null -o ProxyCommand="ssh -i '
    "/project/terraform-container/runner/.terraform/modules/gec-gitlab-runner-1.gitlab-runner-vm.docker-host/"
    "jump_host_gec_vm_z34n4.key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null "
    '-W %h:%p ubuntu@10.17.164.200"'
)


def _u(value):
    return {"__ansible_unsafe": value}


SAMPLE_LIST = {
    "_meta": {
        "hostvars": {
            "10.10.0.161": {
                "ansible_become_password": _u("s3cret"),
                "ansible_connection": _u("ssh"),
                "ansible_password": _u("s3cret"),
                "ansible_port": _u("22"),
                "ansible_ssh_common_args": _u(PROXY),
                "ansible_ssh_host_key_checking": _u("false"),
                "ansible_ssh_retries": _u("15"),
                "ansible_user": _u("operation"),
            }
        },
        "profile": "inventory_legacy",
    },
    "all": {
        "children": [
            "ungrouped",
            "gitlab-runner-jckxy",
            "docker_host",
            "docker_host_uox56",
            "gec_vm_z34n4",
        ]
    },
    "docker_host": {"hosts": ["10.10.0.161", "10.10.0.162"]},
    "docker_host_uox56": {"hosts": ["10.10.0.161"]},
    "gec_vm_z34n4": {"hosts": ["10.10.0.161"]},
    "gitlab-runner-jckxy": {"hosts": ["10.10.0.161"]},
}


@pytest.fixture
def sample_list():
    return copy.deepcopy(SAMPLE_LIST)
