# ansible-ssh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A CLI `ansible-ssh [-i INVENTORY] [--print] TARGET` that resolves a host or `group[N]` from an Ansible inventory and replaces itself with an `ssh` session built from the host's inventory variables.

**Architecture:** Stdlib-only Python package. `ansible-inventory -i <path> --list` produces JSON; we unwrap values, resolve the target to a host, build an `ssh` argv plus environment (askpass for the password fallback), and `os.execvpe` into ssh. Each concern is one module with pure functions; only `cli.py` and `inventory.run_ansible_inventory` touch the outside world.

**Tech Stack:** Python ≥ 3.8 (stdlib only), pytest, setuptools via `pyproject.toml`.

**Spec:** `docs/superpowers/specs/2026-12-17-ansible-ssh-design.md`

## Global Constraints

- Python ≥ 3.8, no runtime dependencies outside the stdlib.
- Default inventory path: `./inventory.yml`; override with `-i/--inventory`.
- Console script name: `ansible-ssh`.
- Info line when a group is given without index, on stderr, exactly:
  `info: no index given, connecting to first member of group '<group>': <host>`
- All errors: message on stderr prefixed `error: `, exit code 2 for user/inventory errors; never exec ssh.
- The password must never appear in argv, in `--print` output, or in any error message.
- Tests never run real `ssh` or `ansible-inventory` (mock `subprocess.run` / `os.execvpe` / `shutil.which`).
- All tests run on Linux; the code may assume POSIX.

## Review Focus

1. Host listed in a group but missing from `_meta.hostvars` → treated as having no vars (connects by its inventory name), not a `KeyError`. Test in Task 1.
2. Malformed targets `web[-1]`, `web[x]`, `web[`, `web[1]x`, empty string → `error:` message, not a traceback. Test in Task 2.
3. `ansible-inventory` writes warnings to stderr and/or exits non-zero, or stdout is not JSON → `error:` with its stderr shown. Test in Task 1.
4. Host-key-checking values in all forms Ansible accepts (`False`, `"false"`, `"no"`, `"0"`, `"off"`, any case) → `StrictHostKeyChecking=no`; `True`/`"yes"` → nothing added. Test in Task 3.
5. Numeric vars arriving as strings (`ansible_port: "22"`) or ints (`22`) → `-p 22` either way. Test in Task 3.

---

## File Structure

```
pyproject.toml                    # package metadata, console script, pytest config
src/ansible_ssh/__init__.py       # __version__
src/ansible_ssh/__main__.py       # `python -m ansible_ssh` -> cli.main
src/ansible_ssh/errors.py         # AnsibleSshError
src/ansible_ssh/inventory.py      # run ansible-inventory, parse, unwrap, Inventory model
src/ansible_ssh/target.py         # parse "name[N]", resolve to a host
src/ansible_ssh/sshcmd.py         # hostvars -> ssh argv + password
src/ansible_ssh/askpass.py        # askpass helper mode + env/sshpass selection
src/ansible_ssh/cli.py            # argparse, wiring, --print, exec
tests/conftest.py                 # shared fixture: sample `--list` JSON (from the spec conversation, passwords redacted)
tests/test_inventory.py
tests/test_target.py
tests/test_sshcmd.py
tests/test_askpass.py
tests/test_cli.py
README.md
```

---

### Task 1: Project scaffold and inventory loading

**Files:**
- Create: `pyproject.toml`, `src/ansible_ssh/__init__.py`, `src/ansible_ssh/errors.py`, `src/ansible_ssh/inventory.py`, `tests/conftest.py`, `tests/test_inventory.py`

**Interfaces:**
- Produces:
  - `class AnsibleSshError(Exception)` in `errors.py` — every user-facing failure; `str(e)` is the message without the `error: ` prefix.
  - `unwrap(value: object) -> object` — recursively replaces `{"__ansible_unsafe": x}` with `x`; leaves `{"__ansible_vault": ...}` dicts untouched.
  - `@dataclass(frozen=True) class Inventory: groups: dict[str, Group]; hostvars: dict[str, dict[str, object]]`
  - `@dataclass(frozen=True) class Group: hosts: list[str]; children: list[str]`
  - `Inventory.vars_for(host: str) -> dict[str, object]` — unwrapped vars, `{}` when absent.
  - `parse_inventory(data: dict) -> Inventory` — every top-level key except `_meta` is a group; missing `hosts`/`children` → `[]`.
  - `run_ansible_inventory(path: str) -> dict` — runs `["ansible-inventory", "-i", path, "--list"]` with `capture_output=True, text=True`.
  - `load_inventory(path: str) -> Inventory`

- [ ] **Step 1: Scaffold.** `pyproject.toml`: name `ansible-ssh`, `requires-python = ">=3.8"`, src layout, `[project.scripts] ansible-ssh = "ansible_ssh.cli:main"`, `[tool.pytest.ini_options] testpaths = ["tests"]`, `pythonpath = ["src"]`. `__init__.py`: `__version__ = "0.1.0"`. `tests/conftest.py`: fixture `sample_list` returning the `ansible-inventory --list` JSON from the design conversation (host `10.10.0.161`, groups `docker_host`, `docker_host_uox56`, `gec_vm_z34n4`, `gitlab-runner-jckxy`, all vars wrapped in `__ansible_unsafe`, both passwords `"s3cret"`), plus a second host `10.10.0.162` in `docker_host` only with no `_meta` entry.

- [ ] **Step 2: Write failing tests** in `tests/test_inventory.py`:

```python
def test_unwrap_nested():
    assert unwrap({"a": {"__ansible_unsafe": "x"}, "b": [{"__ansible_unsafe": 1}]}) == {"a": "x", "b": [1]}

def test_unwrap_keeps_vault():
    v = {"__ansible_vault": "$ANSIBLE_VAULT;1.1;AES256..."}
    assert unwrap(v) == v

def test_parse_groups(sample_list):
    inv = parse_inventory(sample_list)
    assert inv.groups["docker_host"].hosts == ["10.10.0.161", "10.10.0.162"]
    assert "gec_vm_z34n4" in inv.groups["all"].children
    assert "_meta" not in inv.groups

def test_vars_for_unwraps(sample_list):
    v = parse_inventory(sample_list).vars_for("10.10.0.161")
    assert v["ansible_user"] == "operation" and v["ansible_port"] == "22"

def test_vars_for_missing_host_is_empty(sample_list):            # Review Focus 1
    assert parse_inventory(sample_list).vars_for("10.10.0.162") == {}

def test_load_runs_ansible_inventory(monkeypatch, sample_list):
    calls = []
    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(sample_list), "[WARNING]: noise")
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n)
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    load_inventory("inv.yml")
    assert calls == [["ansible-inventory", "-i", "inv.yml", "--list"]]

@pytest.mark.parametrize("rc,out,err,needle", [
    (1, "", "Unable to parse inv.yml", "Unable to parse inv.yml"),   # Review Focus 3
    (0, "not json", "[WARNING]: x", "not valid JSON"),
])
def test_load_failures(monkeypatch, rc, out, err, needle): ...
    # assert raises AnsibleSshError and needle in str(exc)

def test_load_missing_file(monkeypatch):     # message contains "inventory file not found: nope.yml"
def test_load_no_ansible_inventory(monkeypatch):   # which() -> None; message contains "ansible-inventory not found on PATH"
```

- [ ] **Step 3: Run** `pytest tests/test_inventory.py -v` — Expected: FAIL (ImportError).

- [ ] **Step 4: Implement** `errors.py` and `inventory.py` per the Interfaces. `load_inventory` checks in order: file exists (`os.path.exists`), `shutil.which("ansible-inventory")`, return code (message `ansible-inventory failed:\n<stderr>`), JSON parse (message `ansible-inventory output is not valid JSON`).

- [ ] **Step 5: Run** `pytest tests/test_inventory.py -v` — Expected: all PASS.

- [ ] **Step 6: Commit** `feat: load and unwrap ansible-inventory output`

---

### Task 2: Target parsing and resolution

**Files:**
- Create: `src/ansible_ssh/target.py`, `tests/test_target.py`

**Interfaces:**
- Consumes: `Inventory`, `Group`, `AnsibleSshError` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class Target: name: str; index: Optional[int]`
  - `parse_target(text: str) -> Target` — regex `^(?P<name>[^\[\]]+)(?:\[(?P<index>\d+)\])?$`; anything else raises `AnsibleSshError("invalid target '<text>': expected NAME or GROUP[INDEX]")`.
  - `group_members(inv: Inventory, group: str) -> list[str]` — the group's own hosts, then each child's members depth-first in listed order; de-duplicated keeping first occurrence; guards against cycles with a visited set.
  - `@dataclass(frozen=True) class Resolution: host: str; group: Optional[str]; assumed_index: bool`
  - `resolve(inv: Inventory, target: Target) -> Resolution`

- [ ] **Step 1: Write failing tests** in `tests/test_target.py` (build small `Inventory` objects inline):

```python
def test_parse_plain():   assert parse_target("docker_host") == Target("docker_host", None)
def test_parse_indexed(): assert parse_target("docker_host[2]") == Target("docker_host", 2)
def test_parse_ip():      assert parse_target("10.10.0.161") == Target("10.10.0.161", None)

@pytest.mark.parametrize("bad", ["", "web[-1]", "web[x]", "web[", "web[1]x", "[0]"])   # Review Focus 2
def test_parse_invalid(bad):
    with pytest.raises(AnsibleSshError, match="invalid target"): parse_target(bad)

def test_members_flatten_children_dedup():
    # groups: all{children:[a,b]}, a{hosts:[h1,h2]}, b{hosts:[h2,h3]}
    assert group_members(inv, "all") == ["h1", "h2", "h3"]

def test_resolve_host_wins_without_index():
    # host "web" exists and group "web" exists
    assert resolve(inv, Target("web", None)) == Resolution("web", None, False)

def test_resolve_group_no_index_assumes_zero():
    assert resolve(inv, Target("a", None)) == Resolution("h1", "a", True)

def test_resolve_group_index():
    assert resolve(inv, Target("a", 1)) == Resolution("h2", "a", False)

def test_resolve_index_out_of_range_lists_members():
    # match: "index 5 out of range for group 'a'" and "  [0] h1" and "  [1] h2"
def test_resolve_empty_group():          # match: "group 'empty' has no hosts"
def test_resolve_index_on_host():        # host-only name with index -> match: "indexes only apply to groups"
def test_resolve_unknown_lists_groups(): # match: "no host or group named 'nope'" and "available groups:" and each group name, sorted
```

- [ ] **Step 2: Run** `pytest tests/test_target.py -v` — Expected: FAIL (ImportError).

- [ ] **Step 3: Implement** `target.py`. Known hosts = union of all groups' hosts and `hostvars` keys. Without index: host match first, then group with index 0 and `assumed_index=True`. With index: name must be a group (else, if it's a host, the "indexes only apply to groups" error; else unknown). Member listing format: one line per member, `  [i] host`.

- [ ] **Step 4: Run** `pytest tests/test_target.py -v` — Expected: all PASS.

- [ ] **Step 5: Commit** `feat: parse targets and resolve hosts and group indexes`

---

### Task 3: Build the ssh command

**Files:**
- Create: `src/ansible_ssh/sshcmd.py`, `tests/test_sshcmd.py`

**Interfaces:**
- Consumes: `AnsibleSshError`.
- Produces:
  - `@dataclass(frozen=True) class SshCommand: argv: list[str]; address: str; user: Optional[str]; password: Optional[str]`
  - `build_ssh(host: str, hostvars: dict[str, object]) -> SshCommand`
  - `is_false(value: object) -> bool` — `False`, or a string whose lowercase is in `{"false","no","0","off","n"}`.
  - `format_command(argv: list[str]) -> str` — `shlex.join` equivalent (implement with `" ".join(shlex.quote(a) for a in argv)` for 3.8).

Alias precedence and defaults exactly as the spec table (address / user / port / key / extra args / password). Argv order:
`["ssh", "-o", "PreferredAuthentications=publickey,keyboard-interactive,password", ("-o","StrictHostKeyChecking=no")?, ("-p", port)?, ("-i", key)?, ("-l", user)?, *shlex.split(common_args), *shlex.split(extra_args), address]`.
`ansible_connection` allowed values: unset, `ssh`, `smart`, `paramiko`; otherwise `AnsibleSshError("host '<host>' uses ansible_connection=<value>; only ssh is supported")`. A password value that is a dict (vault) → `password=None` and a warning to stderr: `warning: password for '<host>' is vault-encrypted; password fallback disabled`. Key path gets `os.path.expanduser`.

- [ ] **Step 1: Write failing tests** in `tests/test_sshcmd.py`:

```python
def test_sample_host(sample_list):
    vars_ = parse_inventory(sample_list).vars_for("10.10.0.161")
    cmd = build_ssh("10.10.0.161", vars_)
    assert cmd.argv[-1] == "10.10.0.161"
    assert ["-p", "22"] == cmd.argv[cmd.argv.index("-p"):cmd.argv.index("-p") + 2]
    assert ["-l", "operation"] == cmd.argv[cmd.argv.index("-l"):cmd.argv.index("-l") + 2]
    assert "StrictHostKeyChecking=no" in cmd.argv
    proxy = [a for a in cmd.argv if a.startswith("ProxyCommand=")]
    assert proxy == ['ProxyCommand=ssh -i /project/terraform-container/runner/.terraform/modules/gec-gitlab-runner-1.gitlab-runner-vm.docker-host/jump_host_gec_vm_z34n4.key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -W %h:%p ubuntu@10.17.164.200']
    assert cmd.password == "s3cret" and "s3cret" not in cmd.argv

def test_no_vars():  assert build_ssh("h1", {}).argv == ["ssh", "-o", "PreferredAuthentications=publickey,keyboard-interactive,password", "h1"]
def test_ansible_host_overrides_name():   # {"ansible_host": "1.2.3.4"} -> argv[-1] == "1.2.3.4", cmd.address == "1.2.3.4"
def test_alias_precedence():              # ansible_user beats ansible_ssh_user; ansible_ssh_private_key_file beats ansible_private_key_file
def test_key_file_expanded(monkeypatch):  # HOME=/home/u, "~/.ssh/k" -> "-i", "/home/u/.ssh/k"
def test_extra_args_after_common_args():

@pytest.mark.parametrize("port", ["22", 22])                        # Review Focus 5
def test_port_types(port): assert "22" in build_ssh("h", {"ansible_port": port}).argv

@pytest.mark.parametrize("v,expected", [(False, True), ("False", True), ("no", True), ("0", True),
    ("OFF", True), (True, False), ("yes", False)])                   # Review Focus 4
def test_host_key_checking(v, expected):
    assert ("StrictHostKeyChecking=no" in build_ssh("h", {"ansible_ssh_host_key_checking": v}).argv) is expected

def test_unsupported_connection():     # {"ansible_connection": "winrm"} -> AnsibleSshError match "only ssh is supported"
def test_vault_password_disabled(capsys):  # password dict -> cmd.password is None, stderr contains "vault-encrypted"
```

- [ ] **Step 2: Run** `pytest tests/test_sshcmd.py -v` — Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** `sshcmd.py` per the Interfaces.
- [ ] **Step 4: Run** `pytest tests/test_sshcmd.py -v` — Expected: all PASS.
- [ ] **Step 5: Commit** `feat: build ssh command from host variables`

---

### Task 4: Password fallback (askpass helper, sshpass fallback)

**Files:**
- Create: `src/ansible_ssh/askpass.py`, `tests/test_askpass.py`

**Interfaces:**
- Consumes: `SshCommand` (Task 3).
- Produces:
  - Env var names (module constants): `PASSWORD_ENV = "ANSIBLE_SSH_PASSWORD"`, `IDENTITY_ENV = "ANSIBLE_SSH_ASKPASS_IDENTITY"`.
  - `askpass_answer(prompt: str, identity: str, password: str) -> Optional[str]` — returns `password` iff `"password" in prompt.lower()` and `identity in prompt`; else `None`. (OpenSSH prompts look like `operation@10.10.0.161's password: ` and, for keyboard-interactive, `(operation@10.10.0.161) Password: `; the jump host's prompts carry a different `user@host`, so it never receives the target's password.)
  - `run_askpass(argv: list[str], env: Mapping[str, str]) -> int` — helper-mode entry: prints the answer + `\n` to stdout and returns 0, or returns 1 without output.
  - `openssh_version() -> Optional[tuple[int, int]]` — parses `ssh -V` stderr like `OpenSSH_8.9p1 Ubuntu-3` → `(8, 9)`; `None` if unparsable.
  - `@dataclass(frozen=True) class Launch: argv: list[str]; env: dict[str, str]; note: Optional[str]`
  - `prepare_launch(cmd: SshCommand, self_exe: Optional[str], base_env: Mapping[str, str]) -> Launch`

`prepare_launch` rules, in order:
1. `cmd.password is None` → `Launch(cmd.argv, dict(base_env), None)`.
2. OpenSSH ≥ (8, 4) and `self_exe` is an existing executable file → env adds `SSH_ASKPASS=self_exe`, `SSH_ASKPASS_REQUIRE=force`, `PASSWORD_ENV=cmd.password`, `IDENTITY_ENV=f"{cmd.user or getpass.getuser()}@{cmd.address}"`.
3. Else `shutil.which("sshpass")` → argv `["sshpass", "-e", *cmd.argv]`, env adds `SSHPASS=cmd.password`.
4. Else → plain argv, note `"note: cannot pass the password automatically (needs OpenSSH >= 8.4 or sshpass); ssh will prompt"`.

- [ ] **Step 1: Write failing tests** in `tests/test_askpass.py`:

```python
ID = "operation@10.10.0.161"
@pytest.mark.parametrize("prompt", [f"{ID}'s password: ", f"({ID}) Password: "])
def test_answers_target_prompts(prompt): assert askpass_answer(prompt, ID, "pw") == "pw"

@pytest.mark.parametrize("prompt", ["ubuntu@10.17.164.200's password: ",
    "Enter passphrase for key '/k': ", f"Are you sure you want to continue connecting ({ID}) (yes/no)? "])
def test_refuses_other_prompts(prompt): assert askpass_answer(prompt, ID, "pw") is None

def test_run_askpass_prints(capsys):  # run_askpass(["x", f"{ID}'s password: "], {PASSWORD_ENV: "pw", IDENTITY_ENV: ID}) == 0; stdout == "pw\n"
def test_run_askpass_refuses(capsys): # other prompt -> returns 1, stdout == ""

@pytest.mark.parametrize("out,expected", [("OpenSSH_8.9p1 Ubuntu-3ubuntu0.1, OpenSSL 3.0.2", (8, 9)),
    ("OpenSSH_7.4p1, OpenSSL 1.0.2k", (7, 4)), ("garbage", None)])
def test_openssh_version(monkeypatch, out, expected): ...   # mock subprocess.run returning stderr=out

def test_launch_no_password():          # env unchanged, argv unchanged, note None
def test_launch_askpass(tmp_path, monkeypatch):   # version (9,6), self_exe = executable tmp file -> env keys set as above, "pw" not in argv
def test_launch_sshpass(monkeypatch):   # version (7,4), which("sshpass") -> path: argv[:2] == ["sshpass", "-e"], env["SSHPASS"] == "pw"
def test_launch_fallback_note(monkeypatch):  # version (7,4), no sshpass -> note startswith "note: cannot pass the password"
def test_launch_default_user(monkeypatch):   # cmd.user None, getpass.getuser -> "me" -> IDENTITY_ENV == "me@<address>"
```

- [ ] **Step 2: Run** `pytest tests/test_askpass.py -v` — Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** `askpass.py` per the Interfaces.
- [ ] **Step 4: Run** `pytest tests/test_askpass.py -v` — Expected: all PASS.
- [ ] **Step 5: Commit** `feat: password fallback via ssh askpass or sshpass`

---

### Task 5: CLI wiring, --print, README

**Files:**
- Create: `src/ansible_ssh/cli.py`, `src/ansible_ssh/__main__.py`, `tests/test_cli.py`, `README.md`

**Interfaces:**
- Consumes: `load_inventory` (T1), `parse_target`, `resolve` (T2), `build_ssh`, `format_command` (T3), `run_askpass`, `prepare_launch`, `IDENTITY_ENV` (T4).
- Produces: `main(argv: Optional[list[str]] = None) -> int`.

Flow of `main`:
1. If `IDENTITY_ENV` is in `os.environ` → helper mode: `return run_askpass(sys.argv, os.environ)` (ssh invokes us as `SSH_ASKPASS` with the prompt as argv[1]; argparse is skipped).
2. argparse: `-i/--inventory` (default `inventory.yml`), `--print` (store_true), positional `target`, `--version`.
3. `load_inventory` → `parse_target` → `resolve`. If `assumed_index`, print the info line (Global Constraints) to stderr.
4. `build_ssh(host, inv.vars_for(host))`.
5. `--print`: print `format_command(cmd.argv)` to stdout; if `cmd.password`, add a second line `# password fallback: <redacted>`; return 0.
6. `prepare_launch(cmd, os.path.abspath(sys.argv[0]), os.environ)`; print `note` to stderr if set; `os.execvpe(launch.argv[0], launch.argv, launch.env)`.
7. `AnsibleSshError` anywhere → `print("error: " + str(e), file=sys.stderr)`; return 2.

`__main__.py`: `raise SystemExit(main())`.

- [ ] **Step 1: Write failing tests** in `tests/test_cli.py` (monkeypatch `ansible_ssh.cli.load_inventory` to return `parse_inventory(sample_list)`, and `os.execvpe` to record its arguments):

```python
def test_group_without_index_prints_info_and_execs(...):
    # os.execvpe is mocked to record (file, argv, env) and raise Exec, a test-local sentinel exception
    with pytest.raises(Exec): main(["docker_host"])
    assert "info: no index given, connecting to first member of group 'docker_host': 10.10.0.161" in capsys.readouterr().err
    assert recorded_argv[-1] == "10.10.0.161"

def test_default_inventory_path(...):    # load_inventory called with "inventory.yml"
def test_custom_inventory_path(...):     # main(["-i", "x/inv.ini", "docker_host[1]"]) -> called with "x/inv.ini", host 10.10.0.162
def test_print_redacts_password(...):    # main(["--print", "10.10.0.161"]) == 0; stdout has "ProxyCommand=" and "<redacted>", never "s3cret"; execvpe not called
def test_error_exit_code(...):           # main(["nope"]) == 2; stderr startswith "error: no host or group named 'nope'"; execvpe not called
def test_helper_mode(monkeypatch, capsys):  # env IDENTITY_ENV + PASSWORD_ENV set, sys.argv = ["ansible-ssh", f"{ID}'s password: "] -> main() == 0, stdout "s3cret\n"
```

- [ ] **Step 2: Run** `pytest tests/test_cli.py -v` — Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** `cli.py` and `__main__.py` per the flow above.
- [ ] **Step 4: Run** `pytest -v` — Expected: whole suite PASS.
- [ ] **Step 5: Write `README.md`**: install (`pipx install .`), usage examples from the spec's Intent section, the key-then-password behaviour and its OpenSSH ≥ 8.4 / sshpass requirement, and the note that indexes follow Terraform state order.
- [ ] **Step 6: Smoke check** in a venv: `pip install -e . && ansible-ssh --version` → prints `0.1.0`; `ansible-ssh -i does-not-exist.yml web` → `error: inventory file not found: does-not-exist.yml`, exit 2.
- [ ] **Step 7: Commit** `feat: ansible-ssh CLI entry point, --print and README`
