# ansible-ssh

SSH into a host from an Ansible inventory by host name or `GROUP[INDEX]`, using the connection
settings the inventory defines (address, user, port, key, jump host / `ProxyCommand`, password).

Built for inventories produced from Terraform state via the `cloud.terraform` inventory plugin,
but works with any inventory `ansible-inventory` can read (YAML, INI, plugins).

## Install

On a Linux host with `python3` (3.8 or newer), `curl` or `wget`, and `sha256sum` (or `shasum` or
`openssl`):

```sh
curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh
```

This installs the latest release as a single file, `ansible-ssh`, into `~/.local/bin`
(`/usr/local/bin` when run as root). The download is checked against the release's checksum
before anything is replaced. To update, run the same command again (see [Updating](#updating)).

Options (pass them after `sh -s --`):

```sh
curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh -s -- --version v0.1.0
curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh -s -- --prefix /opt/bin
curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh -s -- --uninstall
```

At run time `ansible-ssh` also needs `ssh` and Ansible (`ansible-inventory` on `PATH`); the
installer warns if they are missing.

From a source checkout instead: `pipx install .` (use one or the other: the installer replaces a
pipx-managed `ansible-ssh` link and tells you to run `pipx uninstall ansible-ssh`).

## Updating

Check which version you have:

```sh
ansible-ssh --version
```

The newest version and what changed are on the
[releases page](https://github.com/ipa-big/ansible-ssh/releases) and in
[CHANGELOG.md](CHANGELOG.md).

To update to the latest release, run the install command again:

```sh
curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh
```

- Use the same options as when you installed. If you installed with `--prefix DIR` or as root,
  pass the same `--prefix` or run it as root again; otherwise the update lands in a different
  directory and the old copy stays where it was.
- The new file is downloaded and its checksum checked before the old one is replaced, so a failed
  update leaves your current version working.
- To go to a specific version, including back to an older one, add `--version`:

  ```sh
  curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh -s -- --version v0.1.0
  ```

- Sessions that are already open keep running while you update.

If you installed from a source checkout with pipx, update with `git pull` and then
`pipx install --force .`.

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

## Releasing

Versions follow `MAJOR.MINOR.PATCH`. The version lives only in `src/ansible_ssh/__init__.py`.

1. Set `__version__` in `src/ansible_ssh/__init__.py`.
2. Add a `## [X.Y.Z] - YYYY-MM-DD` section to `CHANGELOG.md`; it becomes the release notes.
3. Commit and push, then tag:

   ```sh
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

The release workflow runs the tests, checks that the tag matches `__version__` and that
`CHANGELOG.md` has a section for it, builds `ansible-ssh.pyz` with its `.sha256`, smoke-tests
it, and publishes the GitHub release. `python scripts/release_tools.py check vX.Y.Z` runs the
same check locally; `python scripts/build_pyz.py` builds into `dist/`.

## Development

```sh
python -m pytest
```
