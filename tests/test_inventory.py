import json
import os
import shutil
import subprocess

import pytest

from ansible_ssh.errors import AnsibleSshError
from ansible_ssh.inventory import load_inventory, parse_inventory, unwrap


def test_unwrap_nested():
    assert unwrap({"a": {"__ansible_unsafe": "x"}, "b": [{"__ansible_unsafe": 1}]}) == {"a": "x", "b": [1]}


def test_unwrap_keeps_vault():
    v = {"__ansible_vault": "$ANSIBLE_VAULT;1.1;AES256..."}
    assert unwrap(v) == v


def test_parse_groups(sample_list):
    inv = parse_inventory(sample_list)
    assert inv.groups["docker_host"].hosts == ["10.10.0.161", "10.10.0.162"]
    assert "gec_vm_z34n4" in inv.groups["all"].children
    assert inv.groups["all"].hosts == []
    assert "_meta" not in inv.groups


def test_vars_for_unwraps(sample_list):
    v = parse_inventory(sample_list).vars_for("10.10.0.161")
    assert v["ansible_user"] == "operation" and v["ansible_port"] == "22"


def test_vars_for_missing_host_is_empty(sample_list):  # Review Focus 1
    assert parse_inventory(sample_list).vars_for("10.10.0.162") == {}


@pytest.fixture
def env_ok(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n)
    monkeypatch.setattr(os.path, "exists", lambda p: True)


def _fake_run(monkeypatch, rc, out, err, calls=None):
    def fake_run(cmd, **kw):
        if calls is not None:
            calls.append(cmd)
        return subprocess.CompletedProcess(cmd, rc, out, err)

    monkeypatch.setattr(subprocess, "run", fake_run)


def test_load_runs_ansible_inventory(monkeypatch, env_ok, sample_list):
    calls = []
    _fake_run(monkeypatch, 0, json.dumps(sample_list), "[WARNING]: noise", calls)
    inv = load_inventory("inv.yml")
    assert calls == [["ansible-inventory", "-i", "inv.yml", "--list"]]
    assert inv.vars_for("10.10.0.161")["ansible_user"] == "operation"


@pytest.mark.parametrize(
    "rc,out,err,needle",
    [
        (1, "", "Unable to parse inv.yml", "Unable to parse inv.yml"),  # Review Focus 3
        (0, "not json", "[WARNING]: x", "not valid JSON"),
    ],
)
def test_load_failures(monkeypatch, env_ok, rc, out, err, needle):
    _fake_run(monkeypatch, rc, out, err)
    with pytest.raises(AnsibleSshError) as exc:
        load_inventory("inv.yml")
    assert needle in str(exc.value)


def test_load_missing_file(monkeypatch):
    monkeypatch.setattr(os.path, "exists", lambda p: False)
    with pytest.raises(AnsibleSshError, match="inventory file not found: nope.yml"):
        load_inventory("nope.yml")


def test_load_no_ansible_inventory(monkeypatch):
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    monkeypatch.setattr(shutil, "which", lambda n: None)
    with pytest.raises(AnsibleSshError, match="ansible-inventory not found on PATH"):
        load_inventory("inv.yml")


def test_load_empty_inventory_shows_warnings(monkeypatch, env_ok):  # Final review Important 4
    empty = {"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped"]}}
    _fake_run(monkeypatch, 0, json.dumps(empty), "[WARNING]: Unable to parse inv.yml as an inventory source")
    with pytest.raises(AnsibleSshError) as exc:
        load_inventory("inv.yml")
    msg = str(exc.value)
    assert "inventory 'inv.yml' contains no hosts" in msg
    assert "Unable to parse inv.yml as an inventory source" in msg
