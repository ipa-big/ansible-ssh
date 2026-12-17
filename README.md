# ansible-ssh

SSH into a host from an Ansible inventory by host name or `GROUP[INDEX]`, using the connection
settings the inventory defines (address, user, port, key, jump host / `ProxyCommand`, password).

Built for inventories produced from Terraform state via the `cloud.terraform` inventory plugin,
but works with any inventory `ansible-inventory` can read (YAML, INI, plugins).

## Install

Requires Python ≥ 3.8 and Ansible (`ansible-inventory` on `PATH`) on a Linux host.

```sh
pipx install .
```

## Usage

```sh
ansible-ssh docker_host[0]                 # first host of group docker_host
ansible-ssh docker_host                    # same; prints a note that index 0 was assumed
ansible-ssh 10.10.0.161                    # a host by its inventory name
ansible-ssh -i infra/inventory.ini gec_vm[1]
ansible-ssh --print docker_host[1]         # show the ssh command (password redacted), don't connect
```

- The inventory defaults to `./inventory.yml`; use `-i/--inventory` for another file.
- A group's hosts include those of its child groups. If the index is out of range, or the name is
  unknown, `ansible-ssh` lists what is available and does not connect.
- Indexes follow the order `ansible-inventory` reports, which for `cloud.terraform` is the order
  of the Terraform state. If Terraform reorders hosts, an index can point at a different VM after
  an apply. The info message and `--print` show which host was picked.

## Authentication: key first, then password

ssh tries public-key authentication first: the inventory's `ansible_ssh_private_key_file`, or
otherwise your usual keys and agent. If that is rejected and the inventory has `ansible_password`,
the password is passed to ssh:

- with OpenSSH ≥ 8.4, through ssh's own `SSH_ASKPASS` hook. `ansible-ssh` answers only the
  target's `user@host` password prompt (as `ssh -G` resolves it); every other prompt (host key
  confirmation, key passphrase, the jump host, one-time codes) is asked on your terminal;
- otherwise through `sshpass`, if it is installed (only for the target's `user@host` prompt);
- otherwise ssh asks you for the password.

`ansible-ssh` doesn't change ssh's order of login methods, so settings in the inventory or your
ssh config still apply.

The password never appears on the command line or in any process's environment. It is written to
a file only you can read, in a private temporary directory that is removed when the ssh session
ends. While a password is in use, `ansible-ssh` stays running as ssh's parent so it can clean up.

If Terraform rebuilds a VM on a reused IP and its host key changed, ssh disables password
authentication for it; inventories that set `-o UserKnownHostsFile=/dev/null` avoid this.

Inventory values that still contain Jinja templates (`{{ ... }}`) are reported as an error,
because `ansible-inventory --list` doesn't render them.

Vault-encrypted passwords are not supported; the password fallback is skipped with a warning.

## Development

```sh
python -m pytest
```
