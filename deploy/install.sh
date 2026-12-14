#!/bin/sh
# Install the `beeherd` command without Python: download the prebuilt one-file binary for this machine from the
# GitHub release, check it against the release's SHA256SUMS, and put it in ~/.local/bin. Stops on any mismatch.
#
#   sh install.sh [VERSION]        VERSION like v0.2.0 (default: the latest release)
#
# Read it first, then run it; do not pipe an unread copy into a shell. Environment:
#   BEEHERD_INSTALL_DIR   target folder (default ~/.local/bin)
#   BEEHERD_RELEASE_BASE  folder URL holding the assets, for mirrors and tests (default: the GitHub release)
# The checksum comes from the same release as the binary: it catches a bad download, not a hijacked release.
set -eu

repo=Githarold/beeherd
dir=${BEEHERD_INSTALL_DIR:-$HOME/.local/bin}

die() { echo "install.sh: $*" >&2; exit 1; }

case "$(uname -s)" in Linux) os=linux ;; Darwin) os=macos ;; *) die "unsupported OS $(uname -s); Windows: see docs/deploy.md" ;; esac
case "$(uname -m)" in x86_64|amd64) arch=x86_64 ;; arm64|aarch64) arch=arm64 ;; *) die "unsupported CPU $(uname -m)" ;; esac
asset=beeherd-$os-$arch

if [ -n "${BEEHERD_RELEASE_BASE:-}" ]; then base=${BEEHERD_RELEASE_BASE%/}
elif [ -n "${1:-}" ]; then base=https://github.com/$repo/releases/download/$1
else base=https://github.com/$repo/releases/latest/download; fi

proto='=https'; [ -z "${BEEHERD_RELEASE_BASE:-}" ] || proto='=https,http,file'  # a custom base is for mirrors and tests
if command -v curl >/dev/null 2>&1; then get() { curl -fsSL --proto "$proto" -o "$2" "$1"; }
elif command -v wget >/dev/null 2>&1; then get() { wget -q -O "$2" "$1"; }
else die "need curl or wget"; fi

if command -v sha256sum >/dev/null 2>&1; then sum() { sha256sum "$1" | cut -d' ' -f1; }
elif command -v shasum >/dev/null 2>&1; then sum() { shasum -a 256 "$1" | cut -d' ' -f1; }
else die "need sha256sum or shasum"; fi

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
get "$base/SHA256SUMS" "$tmp/SHA256SUMS" || die "could not download $base/SHA256SUMS"
get "$base/$asset" "$tmp/$asset" || die "could not download $base/$asset (no build for $os/$arch in this release?)"

want=$(awk -v f="$asset" '$2 == f || $2 == "*" f { print $1 }' "$tmp/SHA256SUMS")
[ -n "$want" ] || die "$asset is not listed in SHA256SUMS"
[ "$(printf '%s\n' "$want" | wc -l)" -eq 1 ] || die "$asset is listed more than once in SHA256SUMS"
have=$(sum "$tmp/$asset")
[ "$have" = "$want" ] || die "CHECKSUM MISMATCH for $asset (expected $want, got $have); nothing installed"

mkdir -p "$dir"
chmod 755 "$tmp/$asset"
mv "$tmp/$asset" "$dir/.beeherd.new" && mv "$dir/.beeherd.new" "$dir/beeherd"
echo "installed $dir/beeherd ($("$dir/beeherd" --version))"
case ":$PATH:" in *":$dir:"*) ;; *) echo "note: $dir is not in your PATH; add it to your shell profile" ;; esac
