#!/bin/sh
# Install, update or remove ansible-ssh from its GitHub releases.
#
#   curl -fsSL https://raw.githubusercontent.com/ipa-big/ansible-ssh/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --version v0.2.0
#   curl -fsSL .../install.sh | sh -s -- --uninstall
set -eu

REPO_URL="https://github.com/ipa-big/ansible-ssh"
BASE_URL="${ANSIBLE_SSH_BASE_URL:-$REPO_URL/releases}"
ASSET="ansible-ssh.pyz"
NAME="ansible-ssh"

usage() {
    cat <<EOF
Usage: install.sh [--version TAG] [--prefix DIR] [--uninstall]

Installs ansible-ssh from $REPO_URL/releases.
Run it again to update.

  --version TAG   install this release (e.g. v0.2.0) instead of the latest
  --prefix DIR    install into DIR (default: /usr/local/bin as root, else ~/.local/bin)
  --uninstall     remove ansible-ssh from the install directory
  -h, --help      show this help
EOF
}

err() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

warn() {
    printf 'warning: %s\n' "$*" >&2
}

have() {
    command -v "$1" >/dev/null 2>&1
}

version=""
prefix=""
uninstall=0
while [ $# -gt 0 ]; do
    case "$1" in
        --version)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            version="$2"
            shift 2
            ;;
        --version=*) version="${1#*=}"; shift ;;
        --prefix)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            prefix="$2"
            shift 2
            ;;
        --prefix=*) prefix="${1#*=}"; shift ;;
        --uninstall) uninstall=1; shift ;;
        -h | --help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

case "$version" in
    "" | v*) ;;
    *) version="v$version" ;;
esac

if [ -n "$prefix" ]; then
    dir="$prefix"
elif [ "$(id -u)" -eq 0 ]; then
    dir="/usr/local/bin"
elif [ -n "${HOME:-}" ]; then
    dir="$HOME/.local/bin"
else
    err "HOME is not set; use --prefix"
fi
target="$dir/$NAME"

if [ "$uninstall" -eq 1 ]; then
    if [ -e "$target" ]; then
        rm -f "$target" || err "cannot remove $target"
        echo "removed $target"
    else
        echo "$NAME is not installed in $dir"
    fi
    exit 0
fi

if ! have python3 || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
    err "python3 >= 3.8 is required"
fi
if have sha256sum; then
    sha256_check() { sha256sum -c "$1"; }
elif have shasum; then
    sha256_check() { shasum -a 256 -c "$1"; }
elif have openssl; then
    sha256_check() {
        expected="$(cut -d ' ' -f 1 "$1")"
        actual="$(openssl dgst -sha256 -r "$ASSET" | cut -d ' ' -f 1)"
        [ -n "$expected" ] && [ "$expected" = "$actual" ]
    }
else
    err "sha256sum, shasum or openssl is required"
fi
if have curl; then
    fetch() { curl -fsSL -o "$2" "$1"; }
elif have wget; then
    fetch() { wget -q -O "$2" "$1"; }
else
    err "curl or wget is required"
fi

if [ -n "$version" ]; then
    url="$BASE_URL/download/$version"
else
    url="$BASE_URL/latest/download"
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM

for file in "$ASSET" "$ASSET.sha256"; do
    if ! fetch "$url/$file" "$tmp/$file"; then
        if [ -n "$version" ]; then
            err "download failed: $url/$file (does release $version exist?)"
        fi
        err "download failed: $url/$file"
    fi
done

(cd "$tmp" && sha256_check "$ASSET.sha256" >/dev/null 2>&1) || err "checksum mismatch, nothing installed"

mkdir -p "$dir" 2>/dev/null || err "cannot create $dir"
chmod 0755 "$tmp/$ASSET"
previous_link=""
if [ -L "$target" ]; then
    previous_link="$(readlink "$target" 2>/dev/null || echo '?')"
fi
staged="$dir/.$NAME.tmp.$$"
if ! cp "$tmp/$ASSET" "$staged" 2>/dev/null || ! chmod 0755 "$staged" || ! mv -f "$staged" "$target"; then
    rm -f "$staged" 2>/dev/null || true
    err "cannot install to $target"
fi

if ! installed="$("$target" --version 2>&1)"; then
    err "installed to $target, but it does not run (is python3 >= 3.8 on PATH, and is $dir not mounted noexec?): $installed"
fi
echo "installed $installed to $target"

if [ -n "$previous_link" ]; then
    warn "replaced symlink $target -> $previous_link (from an earlier 'pipx install'?); run 'pipx uninstall ansible-ssh', then run this installer again"
fi

case ":$PATH:" in
    *":$dir:"*) ;;
    *) warn "$dir is not on your PATH; add: export PATH=\"$dir:\$PATH\"" ;;
esac
for tool in ssh ansible-inventory; do
    have "$tool" || warn "$tool not found; $NAME needs it at run time"
done
