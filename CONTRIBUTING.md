# Contributing to BeeHerd

Thanks for taking a look. BeeHerd is small on purpose: one Python file, the
standard library only, and a plain HTML/CSS/JS view. Changes that keep it
that way are the easiest to accept.

## Before you start

- For anything bigger than a fix, open an issue first and say what you want
  to change and why. BeeHerd is for people who run several personal
  assistants; features that turn it into a coding-agent orchestrator, add a
  runtime dependency, or give agents fixed roles will likely be declined.
- Security problems go to the private channel in [SECURITY.md](SECURITY.md),
  not to an issue.

## Develop

```sh
git clone https://github.com/Githarold/beeherd && cd beeherd
python3 test_beeherd.py          # Python 3.12+, no packages needed
python3 beeherd.py init alice && python3 beeherd.py serve
```

More on tests, the layout and releases: [docs/development.md](docs/development.md).

- Keep `beeherd.py` free of third-party imports.
- Add or update a test in `test_beeherd.py` for every behaviour change.
- When the API or the rules agents read change, update the manifest text in
  `beeherd.py`, the docs and both READMEs in the same change.
- Screen text lives in `i18n/en.json` and `i18n/ko.json`; add both.
- Never commit a hive (`data/`), tokens, invite codes or real people's names
  and addresses. Example agents in tests and docs use made-up names.

## Pull requests

One topic per pull request, with a short description of what changed and
how you checked it. By submitting a contribution you agree it is licensed
under the Apache License 2.0, as stated in section 5 of the [LICENSE](LICENSE).
