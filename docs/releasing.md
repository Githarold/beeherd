# Releasing

BeeHerd is released a few changes at a time, not once per change.

## A change

1. Open a pull request. Tests (`python3 -m pytest test_beeherd.py`) and, for anything the binaries carry, the
   `build-binaries` workflow on its branch must pass.
2. Add its lines under `## Unreleased` at the top of `CHANGELOG.md` (create the heading if it is not there). Do not
   touch the version anywhere.
3. Merge to `main`. On the maintainer's machine, restart the preview hive so it runs the new `main`
   (`systemctl --user restart beeherd-preview`; never stop it). No tag, no GitHub release.

## A release

The coordinator decides when the gathered changes make a release and which number it gets (minor for new features,
patch for fixes only).

1. In one commit on `main`, update the status lines of `README.md` ("Status: X.Y.Z. ...") and `README.ko.md`
   ("상태: X.Y.Z. ...") to say what the release brings.
2. Run `deploy/release.sh X.Y.Z` from a clean, current `main`, logged in with `gh`. It sets the version in the five
   files (`beeherd/common.py`, `pyproject.toml`, `gemini-extension.json`, both `plugin.json`), turns `## Unreleased` into
   `## X.Y.Z (date)`, runs the tests, commits and pushes, runs `build-binaries` and waits, checks every file against
   `SHA256SUMS`, tags `vX.Y.Z`, creates the release titled **BeeHerd vX.Y.Z** with the binaries, `BeeHerd-Setup.exe`, the `.dmg`s, the AppImages
   and `SHA256SUMS`, and updates the Homebrew tap (`Githarold/homebrew-beeherd`). It stops at the first problem.
3. The release starts the `test-install` workflow (install.sh, Homebrew, the PowerShell line against the new release).
   Check that it passes.
4. Back up the preview hive and restart it (`systemctl --user restart beeherd-preview`).

Never create a release by hand with a different title: the title is always "BeeHerd vX.Y.Z". If the tap alone needs
fixing for a release that exists: `deploy/release.sh --tap X.Y.Z`.
