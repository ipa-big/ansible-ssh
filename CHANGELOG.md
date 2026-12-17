# Changelog

All notable changes to this project are documented here. Versions follow
[semantic versioning](https://semver.org/).

## [0.1.1] - 2026-12-17

- A password session now runs its password helper from a private copy of the program, so
  updating `ansible-ssh` while a session is open can't affect that session.
- `install.sh`: verifies downloads with `shasum` or `openssl` when `sha256sum` is missing, and
  warns when it replaces an `ansible-ssh` link from an earlier `pipx install`.

## [0.1.0] - 2026-12-17

First release.

- Connect to a host from an Ansible inventory by host name or `GROUP[INDEX]`; a bare group
  name connects to its first member. Hosts are resolved through `ansible-inventory`, so YAML,
  INI and plugin inventories such as `cloud.terraform` work.
- Connection settings come from the inventory: address, user, port, key file and extra ssh
  arguments such as a jump host `ProxyCommand`.
- Key authentication first, then the inventory's password, passed via ssh's askpass hook
  (OpenSSH 8.4+) or `sshpass`, never on the command line or in the environment.
- `--print` shows the ssh command without connecting.
