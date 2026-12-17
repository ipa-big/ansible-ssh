import pytest

from ansible_ssh.errors import AnsibleSshError
from ansible_ssh.inventory import Group, Inventory
from ansible_ssh.target import Resolution, Target, group_members, parse_target, resolve


@pytest.fixture
def inv():
    return Inventory(
        groups={
            "all": Group(hosts=[], children=["a", "b", "web", "empty"]),
            "a": Group(hosts=["h1", "h2"]),
            "b": Group(hosts=["h2", "h3"]),
            "web": Group(hosts=["web", "h9"]),
            "empty": Group(),
        },
        hostvars={"h1": {}, "lonely": {}},
    )


def test_parse_plain():
    assert parse_target("docker_host") == Target("docker_host", None)


def test_parse_indexed():
    assert parse_target("docker_host[2]") == Target("docker_host", 2)


def test_parse_ip():
    assert parse_target("10.10.0.161") == Target("10.10.0.161", None)


@pytest.mark.parametrize("bad", ["", "web[-1]", "web[x]", "web[", "web[1]x", "[0]"])  # Review Focus 2
def test_parse_invalid(bad):
    with pytest.raises(AnsibleSshError, match="invalid target"):
        parse_target(bad)


def test_members_flatten_children_dedup(inv):
    assert group_members(inv, "all") == ["h1", "h2", "h3", "web", "h9"]


def test_members_cycle_safe():
    cyc = Inventory(groups={"x": Group(hosts=["h"], children=["y"]), "y": Group(children=["x"])}, hostvars={})
    assert group_members(cyc, "x") == ["h"]


def test_resolve_host_wins_without_index(inv):
    assert resolve(inv, Target("web", None)) == Resolution("web", None, False)


def test_resolve_host_only_in_hostvars(inv):
    assert resolve(inv, Target("lonely", None)) == Resolution("lonely", None, False)


def test_resolve_group_no_index_assumes_zero(inv):
    assert resolve(inv, Target("a", None)) == Resolution("h1", "a", True)


def test_resolve_group_index(inv):
    assert resolve(inv, Target("a", 1)) == Resolution("h2", "a", False)


def test_resolve_index_out_of_range_lists_members(inv):
    with pytest.raises(AnsibleSshError) as exc:
        resolve(inv, Target("a", 5))
    msg = str(exc.value)
    assert "index 5 out of range for group 'a'" in msg
    assert "  [0] h1" in msg and "  [1] h2" in msg


def test_resolve_empty_group(inv):
    with pytest.raises(AnsibleSshError, match="group 'empty' has no hosts"):
        resolve(inv, Target("empty", None))


def test_resolve_index_on_host(inv):
    with pytest.raises(AnsibleSshError, match="indexes only apply to groups"):
        resolve(inv, Target("h1", 0))


def test_resolve_unknown_lists_groups(inv):
    with pytest.raises(AnsibleSshError) as exc:
        resolve(inv, Target("nope", None))
    msg = str(exc.value)
    assert "no host or group named 'nope'" in msg and "available groups:" in msg
    assert msg.index("  a") < msg.index("  all") < msg.index("  b") < msg.index("  empty") < msg.index("  web")
