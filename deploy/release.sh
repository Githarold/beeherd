#!/bin/sh
# Release BeeHerd: deploy/release.sh X.Y.Z        (or --tap X.Y.Z: the Homebrew tap only; --pypi X.Y.Z: PyPI only)
# Run on the maintainer's machine, logged in with gh, from a clean and current main. See docs/development.md#releasing.
# A release gathers several merged changes: nobody bumps the version for one change. Each change adds its lines under
# "## Unreleased" in CHANGELOG.md as it merges, and the README status lines name the version before this runs.
#  1. checks main, CHANGELOG ("## Unreleased" with something in it) and the README status lines ("Status: X.Y.Z")
#  2. sets the version in the five files, renames "## Unreleased" to "## X.Y.Z (date)", commits "X.Y.Z" and pushes main
#  3. runs build-binaries on that commit, waits, downloads the files and checks them against SHA256SUMS
#  4. tags vX.Y.Z and creates the release "BeeHerd vX.Y.Z" with every file, notes from CHANGELOG
#  5. updates the Homebrew tap (Githarold/homebrew-beeherd) to this release
#  6. uploads the wheel and sdist of the tag to PyPI (`pipx install beeherd`); skipped without a token: PYPI_TOKEN, TWINE_PASSWORD or ~/.pypirc
set -eu
cd "$(dirname "$0")/.."
repo=Githarold/beeherd; tap=Githarold/homebrew-beeherd
die() { echo "release: $*" >&2; exit 1; }
only=; case "${1:-}" in --tap|--pypi) only=$1; shift ;; esac
v=${1:-}; echo "$v" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || die "usage: deploy/release.sh [--tap|--pypi] X.Y.Z"
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT

update_tap() {
  gh release download "v$v" -R "$repo" -p SHA256SUMS -D "$work" --clobber
  gh repo clone "$tap" "$work/tap" -- -q
  mkdir -p "$work/tap/Formula"
  deploy/brew-formula.sh "$v" "$work/SHA256SUMS" > "$work/tap/Formula/beeherd.rb"
  if git -C "$work/tap" diff --quiet && [ -z "$(git -C "$work/tap" status --porcelain)" ]; then echo "tap already at $v"; return; fi
  git -C "$work/tap" add Formula/beeherd.rb
  git -C "$work/tap" commit -qm "beeherd $v"
  git -C "$work/tap" push -q origin HEAD
  echo "tap: beeherd $v (brew upgrade beeherd)"
}
publish_pypi() {  # built from the tag, not the working tree, so a retry later uploads the same files
  if [ -z "${PYPI_TOKEN:-}${TWINE_PASSWORD:-}" ] && [ ! -f "$HOME/.pypirc" ]; then
    echo "pypi: skipped (no PYPI_TOKEN, TWINE_PASSWORD or ~/.pypirc); later: PYPI_TOKEN=... deploy/release.sh --pypi $v"; return; fi
  if command -v uvx >/dev/null; then build="uvx --from build pyproject-build"; twine="uvx twine"
  elif command -v pipx >/dev/null; then build="pipx run build"; twine="pipx run twine"
  else echo "pypi: skipped (needs uvx or pipx to build and upload)"; return; fi
  git rev-parse -q --verify "refs/tags/v$v" >/dev/null || die "no tag v$v"
  mkdir -p "$work/src" && git archive "v$v" | tar -x -C "$work/src"
  $build --outdir "$work/py" "$work/src" >/dev/null
  $twine check "$work/py"/*
  [ -n "${PYPI_TOKEN:-}" ] && export TWINE_USERNAME=__token__ TWINE_PASSWORD="$PYPI_TOKEN"
  $twine upload --non-interactive "$work/py"/*
  echo "pypi: beeherd $v (pipx install beeherd)"
}
[ "$only" = --tap ] && { update_tap; exit 0; }
[ "$only" = --pypi ] && { publish_pypi; exit 0; }

# 1. where we stand
[ "$(git branch --show-current)" = main ] || die "not on main"
[ -z "$(git status --porcelain)" ] || die "the working tree has changes"
git fetch -q --tags origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || die "main is not origin/main; pull first"
git rev-parse -q --verify "refs/tags/v$v" >/dev/null && die "v$v exists already"
awk '/^## Unreleased/{f=1;next} /^## /{f=0} f && /[^[:space:]]/{n++} END{exit n?0:1}' CHANGELOG.md \
  || die 'CHANGELOG.md needs an "## Unreleased" section with the changes in it'
grep -q "^Status: $v\." README.md && grep -q "^상태: $v\." README.ko.md || die "README.md and README.ko.md status lines must start with \"Status: $v.\" / \"상태: $v.\""

# 2. the version
sed -i.bak "s/^VERSION = \".*\"/VERSION = \"$v\"/" beeherd/common.py
sed -i.bak "s/^version = \".*\"/version = \"$v\"/" pyproject.toml
for f in gemini-extension.json plugins/claude-code/.claude-plugin/plugin.json plugins/codex/.codex-plugin/plugin.json; do
  sed -i.bak "s/\"version\": \"[^\"]*\"/\"version\": \"$v\"/" "$f"
done
sed -i.bak "s/^## Unreleased.*/## $v ($(date -u +%Y-%m-%d))/" CHANGELOG.md
rm -f beeherd/common.py.bak pyproject.toml.bak CHANGELOG.md.bak gemini-extension.json.bak plugins/*/.*-plugin/plugin.json.bak  # sed -i.bak keeps the old mtime
[ "$(grep -c "\"$v\"" beeherd/common.py pyproject.toml gemini-extension.json plugins/claude-code/.claude-plugin/plugin.json plugins/codex/.codex-plugin/plugin.json | grep -c ':1$')" = 5 ] \
  || die "the version did not land in all five files"
python3 -m pytest -q test_beeherd.py >/dev/null || die "tests fail; nothing pushed (git checkout . to undo the version change)"
git commit -qam "$v"
git push -q origin main

# 3. build and check
gh workflow run build-binaries -R "$repo" --ref main
sleep 8
run=$(gh run list -R "$repo" -w build-binaries -b main -L 1 --json databaseId,headSha -q ".[] | select(.headSha == \"$(git rev-parse HEAD)\") | .databaseId")
[ -n "$run" ] || die "no build-binaries run for this commit"
gh run watch "$run" -R "$repo" --exit-status >/dev/null || die "build-binaries run $run failed; the version commit is pushed, the tag is not"
gh run download "$run" -R "$repo" -D "$work/dl"
mkdir "$work/out"; find "$work/dl" -type f -exec mv {} "$work/out/" \;
(cd "$work/out" && sha256sum -c SHA256SUMS) || die "checksums do not match"
case "$(uname -s)-$(uname -m)" in Linux-x86_64) b=beeherd-linux-x86_64 ;; Darwin-arm64) b=beeherd-macos-arm64 ;; *) b= ;; esac
if [ -n "$b" ]; then chmod +x "$work/out/$b"; "$work/out/$b" --version | grep -qx "beeherd $v" || die "$b does not say $v"; fi

# 4. tag and release
awk -v h="## $v " 'index($0, h) == 1 {f=1; next} /^## /{f=0} f' CHANGELOG.md > "$work/notes.md"
git tag -a "v$v" -m "BeeHerd v$v"
git push -q origin "v$v"
gh release create "v$v" -R "$repo" --title "BeeHerd v$v" -F "$work/notes.md" "$work"/out/*

# 5. Homebrew
update_tap

# 6. PyPI
publish_pypi
echo "released BeeHerd v$v: https://github.com/$repo/releases/tag/v$v"
