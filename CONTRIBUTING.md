# Contributing

Bug reports with a run folder attached are the most useful thing you can send.
`runs/<timestamp>/` holds the capture, the exact payload, and every probability,
so a stall can be replayed offline with `--image`.

## Ground rules

- Keep the action set mutually exclusive. Two options that mean the same thing
  split the vote and read as low confidence.
- The classifier picks; code decides facts. Anything the model would have to
  compute (dates, URL validity, whether a field is focused) is computed in code
  and handed over as state.
- Free text only ever comes from `writer.py`, with a structured reply and a
  code-side guard.
- The writer never picks an action. When the classifier stops it may name a focus
  or ask the user, and the classifier takes every step from there. Watch the
  `calls:` line: a change that moves work to the writer should say why.
- Platform calls live in the adapters, `macos.py` and `windows.py`, only. Everything else
  reaches them through `platform_adapter.desktop`, and a new adapter call goes into the
  `Desktop` protocol and both adapters together. The accessibility-tree walk is shared, in
  `ax_walk.py`.
- Never add a path that types a password.

## A task the loop cannot do

Write it as a scenario in `tests/test_scenarios.py`: a page graph on the simulated
computer in `typesafe_computer_use/testing/world.py`, a policy standing in for the classifier, and assertions on
the outcome, the final page, and the actions the world received. Leave it failing under
`xfail` until the loop can do it, then fix the loop rather than the scenario. The
scenarios run the real `runner.run`, so a failure there is an architecture finding, not
a harness one. Every stop rule in the loop was found or fixed that way.

## Before a pull request

```
uv run ruff format .
make check
```

`make` lists every target. CI runs the same on macOS, and the tests again on Linux: they are pure logic, and
`tests/conftest.py` stands in for the platform modules where they cannot be installed. A third job
checks `infra/gcp` (format, validation, and `terraform test` against mock providers) and
`scripts/osworld-gcp`, with no cloud credentials.

Add a replay-based note to the PR when a change alters what the model sees:
which run folder, which step, what the decision was before and after.

## Versions and deprecation

Versions follow [SemVer](https://semver.org). The public API is what `typesafe_computer_use`,
`typesafe_computer_use.browser` and `typesafe_computer_use.testing` export, the command-line
flags, the environment variables, and the run folder's files. Everything else is internal.

Before 1.0 a minor release may change the public API. A name that goes away first keeps
working for one minor release with a `DeprecationWarning` that names its replacement, and the
change is listed under **Deprecated** in `CHANGELOG.md`. From 1.0 on, only a major release
removes anything.

## Releasing

1. Move the **Unreleased** entries in `CHANGELOG.md` under the new version and date, and set
   `version` in `pyproject.toml` to match (`uv version X.Y.Z`).
2. Merge that through a pull request with green checks.
3. Tag the merge commit on `main` and push the tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.

The tag runs `.github/workflows/publish.yml`: it checks the tag matches the version, runs the
tests, builds, and publishes to PyPI through trusted publishing, so no token is stored
anywhere. The `pypi` environment in the repository settings and the trusted publisher on PyPI
must exist first (see `TEARDOWN.md` for both).
