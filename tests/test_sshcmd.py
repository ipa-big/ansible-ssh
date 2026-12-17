import pytest

from ansible_ssh.errors import AnsibleSshError
from ansible_ssh.inventory import parse_inventory
from ansible_ssh.sshcmd import build_ssh, format_command, is_false



def _pair(argv, flag):
    i = argv.index(flag)
    return argv[i : i + 2]


def test_sample_host(sample_list):
    vars_ = parse_inventory(sample_list).vars_for("10.10.0.161")
    cmd = build_ssh("10.10.0.161", vars_)
    assert cmd.argv[-1] == "10.10.0.161"
    assert _pair(cmd.argv, "-p") == ["-p", "22"]
    assert _pair(cmd.argv, "-l") == ["-l", "operation"]
    assert "StrictHostKeyChecking=no" in cmd.argv
    proxy = [a for a in cmd.argv if a.startswith("ProxyCommand=")]
    assert proxy == [
        "ProxyCommand=ssh -i /project/terraform-container/runner/.terraform/modules/gec-gitlab-runner-1.gitlab-runner-vm.docker-host/jump_host_gec_vm_z34n4.key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -W %h:%p ubuntu@10.17.164.200"
    ]
    assert cmd.password == "s3cret" and "s3cret" not in cmd.argv
    assert cmd.user == "operation" and cmd.address == "10.10.0.161"


def test_no_vars():
    cmd = build_ssh("h1", {})
    assert cmd.argv == ["ssh", "h1"]
    assert cmd.user is None and cmd.password is None


def test_ansible_host_overrides_name():
    cmd = build_ssh("web1", {"ansible_host": "1.2.3.4"})
    assert cmd.argv[-1] == "1.2.3.4" and cmd.address == "1.2.3.4"


def test_ssh_host_alias():
    assert build_ssh("web1", {"ansible_ssh_host": "1.2.3.5"}).address == "1.2.3.5"


def test_alias_precedence():
    cmd = build_ssh(
        "h",
        {
            "ansible_user": "a",
            "ansible_ssh_user": "b",
            "ansible_ssh_private_key_file": "/k1",
            "ansible_private_key_file": "/k2",
            "ansible_password": "p1",
            "ansible_ssh_pass": "p2",
            "ansible_port": 2201,
            "ansible_ssh_port": 2202,
        },
    )
    assert _pair(cmd.argv, "-l") == ["-l", "a"]
    assert _pair(cmd.argv, "-i") == ["-i", "/k1"]
    assert _pair(cmd.argv, "-p") == ["-p", "2201"]
    assert cmd.password == "p1"


def test_fallback_aliases():
    cmd = build_ssh("h", {"ansible_ssh_user": "b", "ansible_private_key_file": "/k2", "ansible_ssh_pass": "p2"})
    assert _pair(cmd.argv, "-l") == ["-l", "b"]
    assert _pair(cmd.argv, "-i") == ["-i", "/k2"]
    assert cmd.password == "p2"


def test_key_file_expanded(monkeypatch):
    monkeypatch.setenv("HOME", "/home/u")
    monkeypatch.setenv("USERPROFILE", "/home/u")
    cmd = build_ssh("h", {"ansible_ssh_private_key_file": "~/.ssh/k"})
    assert _pair(cmd.argv, "-i") == ["-i", "/home/u/.ssh/k"]


def test_extra_args_after_common_args():
    cmd = build_ssh("h", {"ansible_ssh_common_args": "-o A=1", "ansible_ssh_extra_args": "-o B=2"})
    assert cmd.argv[-5:] == ["-o", "A=1", "-o", "B=2", "h"]


@pytest.mark.parametrize("port", ["22", 22])  # Review Focus 5
def test_port_types(port):
    assert _pair(build_ssh("h", {"ansible_port": port}).argv, "-p") == ["-p", "22"]


@pytest.mark.parametrize(
    "v,expected",
    [(False, True), ("False", True), ("no", True), ("0", True), ("OFF", True), ("f", True), ("0.0", True),
     (0, True), (0.0, True), (True, False), ("yes", False), (1, False), ("1", False)],
)  # Review Focus 4
def test_host_key_checking(v, expected):
    assert ("StrictHostKeyChecking=no" in build_ssh("h", {"ansible_ssh_host_key_checking": v}).argv) is expected


def test_host_key_checking_alias():
    assert "StrictHostKeyChecking=no" in build_ssh("h", {"ansible_host_key_checking": "false"}).argv


def test_is_false():
    assert is_false("N") and is_false(False) and not is_false(None) and not is_false("true")


@pytest.mark.parametrize("conn", ["ssh", "smart", "paramiko"])
def test_supported_connections(conn):
    build_ssh("h", {"ansible_connection": conn})


def test_unsupported_connection():
    with pytest.raises(AnsibleSshError, match="only ssh is supported"):
        build_ssh("h", {"ansible_connection": "winrm"})


def test_vault_password_disabled(capsys):
    cmd = build_ssh("h", {"ansible_password": {"__ansible_vault": "$ANSIBLE_VAULT;1.1;AES256..."}})
    assert cmd.password is None
    assert "warning: password for 'h' is vault-encrypted" in capsys.readouterr().err


def test_format_command_quotes():
    assert format_command(["ssh", "-o", "ProxyCommand=ssh -W %h:%p j", "h"]) == "ssh -o 'ProxyCommand=ssh -W %h:%p j' h"


def test_auth_order_not_forced():  # deferred minor 4: leave ssh's own order and the user's config alone
    argv = build_ssh("h", {"ansible_ssh_common_args": "-o PreferredAuthentications=password"}).argv
    assert [a for a in argv if "PreferredAuthentications" in a] == ["PreferredAuthentications=password"]


@pytest.mark.parametrize(
    "var,value",
    [
        ("ansible_host", "{{ hostvars['x'].ip }}"),
        ("ansible_user", "{{ user }}"),
        ("ansible_port", "{{ port }}"),
        ("ansible_ssh_private_key_file", "{{ key }}"),
        ("ansible_ssh_common_args", "-o ProxyJump={{ jump }}"),
        ("ansible_password", "{{ vault_pw }}"),
    ],
)
def test_unrendered_template_is_an_error(var, value):  # deferred minor 3
    with pytest.raises(AnsibleSshError) as exc:
        build_ssh("h", {var: value})
    msg = str(exc.value)
    assert f"{var} for host 'h' contains an unrendered template" in msg
    if var == "ansible_password":
        assert "vault_pw" not in msg
