#!/usr/bin/env python3
"""Recompute the release image's four inputs from the newest release tags.

The release image is built from four files that must move together:

- `docker/pypi-requirements.txt` — exact `tai42-<name>[extras]==<version>` pins.
  The target per package is the newest stable release tag
  (`tai42-<name>-v<version>`) in the monorepo. PyPI's JSON API sits behind a CDN
  cache and can lag a publish by minutes, so it is polled until it serves that
  version (or newer). Only already-pinned packages are touched — the roster
  itself never changes here.
- `docker/STUDIO_REF` — the full 40-hex commit sha of the newest stable
  `v<major>.<minor>.<patch>` release tag in the studio repository. An annotated
  tag is dereferenced to the commit it points at.
- `docker/E2E_REF` — the newest stable `tai42-e2e-v<major>.<minor>.<patch>`
  release tag in the monorepo: the e2e suite the release pipeline runs against
  the image, recorded as the image's `ai.tai42.e2e.ref` label.
- `docker/pypi-constraints.txt` — the export (export_lock_constraints.py) of the
  monorepo's `uv.lock` at the release that holds every pinned version: the
  third-party versions the pinned packages were tested on together. A release
  need not move every package, so it is the tag of the package released last.

All inputs are always recomputed from tags, never from the event that started
the run, so any run produces the same consistent set and a newer run supersedes
an older one losslessly.

Every failure exits non-zero with a `::error::` line: a pinned package with no
release tag, a tagged version PyPI never serves, a studio repository with no
stable release tag, a tag that does not resolve to a 40-hex commit sha, a
monorepo with no stable tai42-e2e release tag, no release whose lock holds every
pin, or a lock that cannot be read or exported. Nothing is skipped silently and no file is written unless
every input resolved.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from check_e2e_ref import is_e2e_ref
from export_lock_constraints import ExportError, export_constraints

USER_AGENT = "tai-distribution-refresh-image-inputs"
PYPI_DEADLINE = 600  # seconds to wait for PyPI's index per package
PYPI_POLL_INTERVAL = 15

PIN = re.compile(r"^(tai42-[a-z0-9-]+)(\[[^]]*\])?==(\S+)$")
MONOREPO_TAG = re.compile(r"^refs/tags/(tai42-[a-z0-9-]+)-v(\S+)$")
STUDIO_TAG = re.compile(r"^refs/tags/v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SHA = re.compile(r"^[0-9a-f]{40}$")
E2E_COMPONENT = "tai42-e2e"
LOCK_FILES = ("pyproject.toml", "uv.lock")  # all the export reads

VersionKey = tuple[tuple[int, ...], int]
GitHubGet = Callable[[str], Any]
GitHubRaw = Callable[[str], bytes]
Export = Callable[[Path], str]
PyPIGet = Callable[[str], "dict[str, Any] | None"]


class RefreshError(Exception):
    """A failure that leaves an image input without an authoritative value."""


def stable_key(version: str) -> VersionKey | None:
    """Sort key for a stable version, None for a pre-release.

    The local-version segment is split off first, then a trailing `.post<N>`: a
    post-release is a stable final, so it must clear the letter test that
    rejects a pre-release identifier (rc/a/b/dev). Its N then orders
    `X.Y.Z.postN` after `X.Y.Z`.
    """
    base = version.split("+")[0]
    post = re.search(r"\.post(\d+)$", base)
    release = base[: post.start()] if post else base
    if re.search(r"[a-zA-Z]", release.replace(".", "")):
        return None
    return (
        tuple(int(p) for p in release.split(".")),
        int(post.group(1)) if post else 0,
    )


def matching_refs(github_get: GitHubGet, repo: str, prefix: str) -> list[dict]:
    """Every tag ref of `repo` whose name starts with `prefix`.

    The matching-refs endpoint may serve every match in one response or honor
    page/per_page, so pages are walked until one contributes no new ref.
    """
    refs: list[dict] = []
    seen: set[str] = set()
    page = 1
    while True:
        batch = github_get(f"repos/{repo}/git/matching-refs/tags/{prefix}?per_page=100&page={page}")
        new_refs = [r for r in batch if r["ref"] not in seen]
        if not new_refs:
            return refs
        for ref in new_refs:
            seen.add(ref["ref"])
            refs.append(ref)
        page += 1


def tagged_latest(github_get: GitHubGet, monorepo: str) -> dict[str, tuple]:
    """Newest stable tagged version per component, from the monorepo's tags."""
    latest: dict[str, tuple] = {}
    for ref in matching_refs(github_get, monorepo, "tai42-"):
        m = MONOREPO_TAG.match(ref["ref"])
        if not m:
            continue
        name, version = m.groups()
        key = stable_key(version)
        if key and (name not in latest or key > latest[name][0]):
            latest[name] = (key, version)
    return latest


def pypi_best(pypi_get: PyPIGet, name: str) -> tuple | None:
    """Newest stable, non-yanked version PyPI's index currently serves.

    None while the package is not visible on PyPI at all.
    """
    data = pypi_get(name)
    if data is None:
        return None
    best = None
    for version, files in data["releases"].items():
        if not files or all(f.get("yanked") for f in files):
            continue
        key = stable_key(version)
        if key and (best is None or key > best[0]):
            best = (key, version)
    return best


def refresh_pins(
    text: str,
    tags: dict[str, tuple],
    pypi_get: PyPIGet,
    monorepo: str,
    *,
    deadline: float = PYPI_DEADLINE,
    poll_interval: float = PYPI_POLL_INTERVAL,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Return the requirements text with every `tai42-*` pin at its target."""
    out = []
    for line in text.splitlines(keepends=True):
        m = PIN.match(line.strip())
        if not m:
            out.append(line)
            continue
        name, extras, current = m.groups()
        if name not in tags:
            raise RefreshError(f"no release tag for {name} in {monorepo}")
        target = tags[name]
        until = clock() + deadline
        while True:
            best = pypi_best(pypi_get, name)
            if best and best[0] >= target[0]:
                break
            if clock() > until:
                raise RefreshError(
                    f"{name} {target[1]} is tagged in {monorepo} but PyPI still "
                    f"serves {best[1] if best else 'nothing'} after {deadline}s"
                )
            print(f"waiting for {name}=={target[1]} on PyPI…")
            sleep(poll_interval)
        new = best[1]
        if new != current:
            print(f"{name}: {current} -> {new}")
        out.append(f"{name}{extras or ''}=={new}\n")
    return "".join(out)


def tag_commit(github_get: GitHubGet, repo: str, ref: dict) -> str:
    """The commit sha a tag ref points at, dereferencing annotated tags."""
    obj = ref["object"]
    seen: set[str] = set()
    while obj["type"] == "tag":
        if obj["sha"] in seen:
            raise RefreshError(f"{ref['ref']} in {repo} is a cyclic tag chain")
        seen.add(obj["sha"])
        obj = github_get(f"repos/{repo}/git/tags/{obj['sha']}")["object"]
    if obj["type"] != "commit":
        raise RefreshError(f"{ref['ref']} in {repo} points at a {obj['type']}, not a commit")
    sha = obj["sha"]
    if not SHA.match(sha):
        raise RefreshError(f"{ref['ref']} in {repo} resolves to '{sha}', not a 40-hex commit sha")
    return sha


def studio_release_commit(github_get: GitHubGet, studio_repo: str) -> tuple[str, str]:
    """(tag, commit sha) of the newest stable `v<semver>` tag in the studio repo."""
    newest = None
    for ref in matching_refs(github_get, studio_repo, "v"):
        m = STUDIO_TAG.match(ref["ref"])
        if not m:
            continue
        key = tuple(int(p) for p in m.groups())
        if newest is None or key > newest[0]:
            newest = (key, ref)
    if newest is None:
        raise RefreshError(f"no stable v<major>.<minor>.<patch> tag in {studio_repo}")
    ref = newest[1]
    return ref["ref"].removeprefix("refs/tags/"), tag_commit(github_get, studio_repo, ref)


def e2e_release_tag(tags: dict[str, tuple], monorepo: str) -> str:
    """The newest stable tai42-e2e release tag name, from the monorepo's tag map."""
    if E2E_COMPONENT not in tags:
        raise RefreshError(f"no release tag for {E2E_COMPONENT} in {monorepo}")
    tag = f"{E2E_COMPONENT}-v{tags[E2E_COMPONENT][1]}"
    if not is_e2e_ref(tag):
        raise RefreshError(
            f"the newest stable {E2E_COMPONENT} tag in {monorepo} is {tag}, not a "
            f"plain {E2E_COMPONENT}-v<major>.<minor>.<patch> release tag"
        )
    return tag


def lock_constraints(github_raw: GitHubRaw, monorepo: str, pins: str, export: Export) -> tuple[str, str]:
    """(tag, constraints text) of the pinned release whose lock holds every pin."""
    matches = [m for line in pins.splitlines() if (m := PIN.match(line.strip()))]
    pinned = [(m.group(1), m.group(3)) for m in matches]
    refused = []
    for package, version in pinned:
        tag = f"{package}-v{version}"
        text = export_at(github_raw, monorepo, tag, export)
        held = set(text.splitlines())
        lacks = [pin for n, v in pinned if (pin := f"{n}=={v}") not in held]
        if not lacks:
            return tag, text
        refused.append(f"{tag} lacks {', '.join(lacks)}")
    raise RefreshError(f"no release in {monorepo} holds every pin in its uv.lock: {'; '.join(refused)}")


def export_at(github_raw: GitHubRaw, monorepo: str, tag: str, export: Export) -> str:
    """The constraints text of the monorepo's lock at `tag`."""
    with tempfile.TemporaryDirectory() as workspace:
        for name in LOCK_FILES:
            try:
                content = github_raw(f"repos/{monorepo}/contents/{name}?ref={tag}")
            except urllib.error.URLError as err:
                raise RefreshError(f"{name} at {tag} in {monorepo}: {err}") from err
            (Path(workspace) / name).write_bytes(content)
        return export(Path(workspace))


def github_read(token: str, path: str, accept: str) -> bytes:
    """The bytes GitHub's API answers for `path` in the media type `accept`."""
    headers = {"Authorization": f"Bearer {token}", "Accept": accept, "User-Agent": USER_AGENT}
    with urllib.request.urlopen(
        urllib.request.Request(f"https://api.github.com/{path}", headers=headers), timeout=30
    ) as resp:
        return resp.read()


def github_getter(token: str) -> GitHubGet:
    """Reads an API path's JSON document."""

    def get(path: str) -> Any:
        return json.loads(github_read(token, path, "application/vnd.github+json"))

    return get


def github_raw_getter(token: str) -> GitHubRaw:
    """Reads a file's bytes: the JSON media type serves no content above 1 MB."""

    def get(path: str) -> bytes:
        return github_read(token, path, "application/vnd.github.raw+json")

    return get


def pypi_get(name: str) -> dict[str, Any] | None:
    """The package's PyPI document, None while PyPI does not know the package."""
    headers = {"Cache-Control": "no-cache", "User-Agent": USER_AGENT}
    try:
        with urllib.request.urlopen(
            urllib.request.Request(f"https://pypi.org/pypi/{name}/json", headers=headers), timeout=30
        ) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise


def _required(value: str | None, message: str) -> str:
    if not value:
        raise RefreshError(message)
    return value


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monorepo", default=os.environ.get("MONOREPO"))
    parser.add_argument("--studio-repo", default=os.environ.get("STUDIO_REPO"))
    parser.add_argument("--pins", default="docker/pypi-requirements.txt")
    parser.add_argument("--studio-ref-file", default="docker/STUDIO_REF")
    parser.add_argument("--e2e-ref-file", default="docker/E2E_REF")
    parser.add_argument("--constraints", default="docker/pypi-constraints.txt")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    github_get: GitHubGet | None = None,
    github_raw: GitHubRaw | None = None,
    export: Export = export_constraints,
    pypi: PyPIGet = pypi_get,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
) -> int:
    """Recompute the four inputs and write them once every one resolved; the exit code."""
    args = _parse_args(argv)
    try:
        monorepo = _required(args.monorepo, "--monorepo is required (or set MONOREPO)")
        studio_repo = _required(args.studio_repo, "--studio-repo is required (or set STUDIO_REPO)")
        if github_get is None or github_raw is None:
            token = _required(os.environ.get("GH_TOKEN"), "GH_TOKEN is required to read release tags")
            github_get = github_get or github_getter(token)
            github_raw = github_raw or github_raw_getter(token)

        tags = tagged_latest(github_get, monorepo)
        pins_path = Path(args.pins)
        pins = refresh_pins(
            pins_path.read_text(encoding="utf-8"),
            tags,
            pypi,
            monorepo,
            clock=clock,
            sleep=sleep,
        )

        tag, sha = studio_release_commit(github_get, studio_repo)
        ref_path = Path(args.studio_ref_file)
        current_ref = ref_path.read_text(encoding="utf-8").strip()
        if sha != current_ref:
            print(f"STUDIO_REF: {current_ref} -> {sha} ({tag})")

        e2e_ref = e2e_release_tag(tags, monorepo)
        e2e_path = Path(args.e2e_ref_file)
        current_e2e = e2e_path.read_text(encoding="utf-8").strip()
        if e2e_ref != current_e2e:
            print(f"E2E_REF: {current_e2e} -> {e2e_ref}")

        lock_tag, constraints = lock_constraints(github_raw, monorepo, pins, export)
        constraints_path = Path(args.constraints)
        if constraints != constraints_path.read_text(encoding="utf-8"):
            print(f"{constraints_path.name}: exported from uv.lock at {lock_tag}")
    except (RefreshError, ExportError) as exc:
        print(f"::error::{exc}")
        return 1

    pins_path.write_text(pins, encoding="utf-8")
    ref_path.write_text(f"{sha}\n", encoding="utf-8")
    e2e_path.write_text(f"{e2e_ref}\n", encoding="utf-8")
    constraints_path.write_text(constraints, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
