# ansible-ssh — design

Date: 2026-12-17
Status: approved

## Intent

VMs are created with Terraform. The Ansible inventory comes from the Terraform state through the
`cloud.terraform` inventory plugin. After a `terraform apply`, the user wants to SSH into one of the
new hosts with a single command, without looking up its IP, user, jump host or password.

```
ansible-ssh docker_host[0]          # first host of group docker_host
ansible-ssh docker_host             # same; prints a note that index 0 was assumed
ansible-ssh 10.10.0.161             # a host by its inventory name
ansible-ssh -i infra/inventory.ini gec_vm[1]
```

## Goals

- Connect to a host named directly, or to the Nth host of a group (`group[N]`).
- Read `./inventory.yml` by default, and accept another path through `-i/--inventory`. Both YAML
  and INI inventories work, including plugin inventories such as `cloud.terraform`.
- Connect the way Ansible would: use the address, user, port and extra SSH options (for example
  the `ProxyCommand` jump host) from the inventory's host variables.
- Try key authentication first. If the key is rejected, fall back to `ansible_password`.
- Read the inventory fresh on every run, because each apply rewrites it.

## Non-goals

- Ranges or Ansible's full pattern syntax (`web[0:2]`, `web:&db`, wildcards).
- Running remote commands, copying files (scp/sftp), or connecting to several hosts at once.
- Becoming root with `ansible_become_password`.
- Connection types other than `ssh`, such as `winrm` or `local`.

## Anti-goals

- Silently connecting to a host other than the one asked for. When a name or index can't be
  resolved, the tool stops with an error and never guesses.
- Leaking the password: no password on the command line, in process listings, in `--print`
  output or in error messages.
- Caching inventory or host data between runs.

## Constraints

- Runs on a Linux host where Ansible is installed (`ansible-inventory` is on `PATH`) and the
  Terraform project is accessible.
- A `cloud.terraform` `inventory.yml` contains only plugin config, so the hosts exist only after
  Ansible evaluates it. The tool therefore has to go through `ansible-inventory`.
- Host variables in `ansible-inventory --list` output are wrapped (`{"__ansible_unsafe": "..."}`)
  and have to be unwrapped.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Python, stdlib only. Runs `ansible-inventory -i <path> --list`, parses the JSON, resolves the target, then `exec`s `ssh`. | The `--list` JSON is a stable public format, and the tool runs with any Python and any Ansible install. The group/index lookup has to be written by hand, but it is small. |
| B | Python using Ansible's internal `InventoryManager` / `VariableManager`. | Full pattern syntax and vault decryption for free. But it must run in exactly Ansible's Python environment, and that internal API is not a public interface, so Ansible upgrades can break it. |
| C | Bash + `jq`. | Smallest option. But safely splitting a quoted `ProxyCommand` into `ssh` arguments is fragile in shell, and the password fallback is awkward. |

A compiled tool (Go or Rust) was dropped: it would still have to call `ansible-inventory`, so it
gains nothing beyond being a single binary.

The user chose **A**.

## Decided behaviour

### CLI

```
ansible-ssh [-i INVENTORY] [--print] TARGET
```

- `-i/--inventory`: defaults to `./inventory.yml`. Passed unchanged to `ansible-inventory -i`.
- `TARGET`: `name` or `name[N]`, where N is a non-negative integer.
- `--print` *(my call)*: print the `ssh` command that would run, with the password redacted, and
  exit without connecting. Useful for debugging jump-host options.

### Resolving the target

1. With an index (`name[N]`), `name` must be a group. The tool takes the group's hosts in order,
   including hosts of child groups (depth-first in listed order, duplicates removed, first
   occurrence kept), and picks index N.
2. Without an index, the tool first looks for a host named `name` and connects to it directly.
3. Otherwise, if `name` is a group, the tool uses index 0 and prints to stderr:
   `info: no index given, connecting to first member of group 'docker_host': 10.10.0.161`
   *(The user's decision.)*
4. Errors go to stderr, exit with a non-zero code, and never connect:
   - Unknown name: say so, and list the available groups.
   - Index out of range, or an empty group: list the group's members with their indexes.
   - An index on a host name: say that indexes only apply to groups.

Host order is whatever `ansible-inventory` reports, which for `cloud.terraform` follows the
Terraform state. If Terraform reorders hosts, `group[1]` can point at a different VM after an
apply. That is accepted. `--print` and the info message show which host was picked.

### Building the ssh command

Values are read from `_meta.hostvars[host]` (unwrapping `__ansible_unsafe`), with Ansible's
variable aliases:

| ssh setting | Variables, first one set wins | Default |
|---|---|---|
| address | `ansible_host`, `ansible_ssh_host` | inventory host name |
| user | `ansible_user`, `ansible_ssh_user` | ssh's default |
| port | `ansible_port`, `ansible_ssh_port` | ssh's default |
| key | `ansible_ssh_private_key_file`, `ansible_private_key_file` | ssh's normal keys and agent |
| extra args | `ansible_ssh_common_args`, then `ansible_ssh_extra_args` | none |
| password | `ansible_password`, `ansible_ssh_pass` | none |

- Extra args are split with `shlex.split`, so the quoted `ProxyCommand` stays one argument.
- If `ansible_ssh_host_key_checking` (or `ansible_host_key_checking`) is false, the tool adds
  `-o StrictHostKeyChecking=no`.
- If `ansible_connection` is set and isn't `ssh` (or `smart`/`paramiko`), the tool stops with an
  error.
- Ignored: `ansible_become_*`, `ansible_ssh_retries`, and other variables that don't affect an
  interactive login.
- The tool replaces itself with `ssh` (`os.execvp`), so the terminal belongs to the session and
  ssh's exit code is the tool's exit code.

### Key first, then password

- `ssh` is run with `-o PreferredAuthentications=publickey,keyboard-interactive,password`. ssh tries
  the key (the inventory's key file, or else your normal keys and agent) and only then asks for a
  password.
- When the inventory has a password, the tool hands it to ssh through OpenSSH's askpass hook:
  `SSH_ASKPASS` points at the tool itself in a helper mode, `SSH_ASKPASS_REQUIRE=force` is set
  (OpenSSH ≥ 8.4), and the password travels in an environment variable that only the helper
  reads. The password never appears in arguments, so it never appears in `ps`.
- Without a password in the inventory, ssh prompts interactively as usual.

## Left to the builder

- Packaging: a `pyproject.toml` with an `ansible-ssh` console entry point, installable through
  `pipx`. Minimum Python 3.8.
- Tests: pytest. Use JSON fixtures shaped like real `cloud.terraform` output (passwords redacted),
  and mock the `ansible-inventory` call. Cover: target parsing, child-group flattening, the
  host-vs-group lookup order, error messages, alias precedence, shlex splitting of the
  `ProxyCommand`, and the built ssh argv/env. Run no real ssh in tests.
- The askpass helper should answer only password prompts. For other prompts (a key passphrase, a
  host-key confirmation), it should fail so ssh asks on the terminal or aborts rather than receive
  the password. The `ProxyCommand`'s inner ssh inherits the environment, so the helper must not
  hand the target's password to the jump host's prompts by accident. One way is to prompt-match
  on the target's `user@host`.
- On OpenSSH older than 8.4, use `sshpass` if it is on `PATH`, otherwise fall back to an
  interactive prompt with a one-line note.
- If the password is vault-encrypted (`__ansible_vault` in the JSON), skip the password fallback
  with a warning. No vault support in v1.
- Clear messages when `ansible-inventory` is missing, the inventory file doesn't exist, or
  `ansible-inventory` fails (show its stderr).
