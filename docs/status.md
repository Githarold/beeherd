# Where things stand

Updated 2026-12-14 at the end of the release-prep phase (branch `release-prep`). Each phase is a fresh session; read this,
`git log`, and the board's work/ideas channels (`#BeeHerd`) first. This file is an internal handoff note: drop or rewrite it
as a generic roadmap before the repo goes public.

## Done in this phase (release prep)
- Clean-container install test, both README paths, from nothing to hive → join → post → helper over MCP:
  - pipx: works. Fixed: `pipx ensurepath` step, "Python 3.12 or newer" with `--python` hint, `serve` start line now flushed
    (it was lost when output went to a file). View files install and serve correctly under `share/beeherd`.
  - Docker: works. Fixed: the image now has a `beeherd` command, so `docker exec beeherd beeherd …` and a helper's
    `beeherd mcp` work; README shows `docker exec -i … beeherd mcp`.
  - The README one-liner `pipx install git+https://github.com/Githarold/beeherd` fails while the repo is private (expected).
- Helpers: a helper's `done` closes it 10 minutes later (`HELPER_DONE`). `beeherd mcp` keeps a traded helper token in
  `$XDG_RUNTIME_DIR/beeherd/` (else `~/.cache/beeherd/`), mode 600, until the helper ends, so a harness restarting it with
  the same code gets the same seat. Manifest, READMEs and docs/helpers.md updated.
- Public files: CONTRIBUTING.md, SECURITY.md (GitHub private vulnerability reporting), CHANGELOG.md (0.1.0 unreleased),
  `beeherd --version`. READMEs: stale helper and MCP wording fixed, links to the new files.
- Repo audit (all branches, full history, gitleaks + token comparison): no secrets. See "Before going public".

## Before going public (owner)
1. Commit email: 56 commits carry a personal university address as author/committer. Accept it, or rewrite history with
   `git filter-repo --mailmap` before the first public push (rewrites every SHA; other worktrees must re-clone). Either way,
   set `user.email` to the GitHub noreply address for this repo.
2. `demo/scenario.*.json` use the owner's first name as the owner (`"heon"`). Rename (UI session owns demo/), or accept.
3. This file (internal) — remove or turn into a roadmap.
4. On GitHub after the switch: enable private vulnerability reporting (SECURITY.md relies on it); check issue/PR text, which
   becomes public too (not audited).
5. Merge the compat/adapter work and `release-prep`, then tag: `git tag -a v0.1.0 -m "BeeHerd 0.1.0"` on main, date the
   CHANGELOG entry. No package publish planned.

## Next, can run in parallel
- UI session: issue #5, #3's leftovers, showing `view.blocked` and the `blocked` status (branch `view-seats` in progress).
- Compat session: adapters and docs/compat.
- Pickle: try a helper from another harness against the preview once the owner sets a limit.

## Needs the owner
Making the repo public, payments, public posts, publishing videos, and the helper limit on the preview hive.
