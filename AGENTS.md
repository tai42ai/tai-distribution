# AGENTS.md

Contributor and agent rules for this repository. Terse by design.

## Commits

Conventional Commits. The type sets the release:

| Type | Release |
| --- | --- |
| `fix:` | patch |
| `feat:` | minor |
| `feat!:` or a `BREAKING CHANGE:` footer | major |
| `chore:` `docs:` `test:` `ci:` `refactor:` `perf:` `build:` `style:` | none |

release-please parses merged commits and raises a release PR; a human merges it,
which tags `v<version>` and publishes. Non-conforming commits and PR titles fail
the `commitlint` check.

## Build, test, lint

```sh
hadolint docker/Dockerfile
docker build -f docker/Dockerfile --build-arg SOURCE=pypi --build-arg STUDIO_REF="$(cat docker/STUDIO_REF)" --build-arg E2E_REF="$(cat docker/E2E_REF)" -t tai-ci:local .
docker compose -f compose/docker-compose.yml config -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pyright
uv run --locked vulture
python3 .tai42-lint/check_import_cycles.py
uv run --locked pytest scripts -q
```

CI also scans for unused code with the tests left out, and for repeated code with
jscpd on `.tai42-lint/jscpd.json`. The files of `.tai42-lint/` are a copy of
tai42-lint's and are never edited by hand.

## Comments and docs

Terse, constraint-only, present tense. State the constraint and why it holds, not
what changed. No history notes.

## Rules

- Release notes are generated onto the GitHub Release by release-please.
- Loud errors: a failure fails the run. No silent fallbacks, no `|| true`, no
  swallowed exceptions, no compatibility shims.
- The workflows under `.github/workflows/` are the source of truth for commands;
  keep this file in step with them.
