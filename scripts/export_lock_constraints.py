#!/usr/bin/env python3
"""Print a uv workspace's locked versions as a constraints file.

The export covers every member of the workspace with all its extras, leaves out
the development groups, and keeps each version's environment markers, so one file
serves every platform. The members follow at the versions the lock names, so an
install that asks for a member of another release than the lock's is refused by
the resolver. It reads the workspace's root `pyproject.toml` and `uv.lock` alone
and never updates the lock.

A failed export raises and exits non-zero.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

EXPORT = [
    "uv",
    "export",
    "--frozen",
    "--all-packages",
    "--all-extras",
    "--no-dev",
    "--no-emit-workspace",
    "--no-hashes",
    "--no-annotate",
]


class ExportError(Exception):
    """A workspace whose lock cannot be exported."""


def export_constraints(workspace: Path) -> str:
    """The constraints text of the lock in `workspace`."""
    result = subprocess.run(  # noqa: S603 the arguments are the constant above
        EXPORT, cwd=workspace, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise ExportError(f"uv export in {workspace} exited {result.returncode}: {result.stderr.strip()}")
    lock = tomllib.loads((workspace / "uv.lock").read_text(encoding="utf-8"))
    members = lock["manifest"]["members"]
    pins = sorted(
        f"{package['name']}=={package['version']}\n" for package in lock["package"] if package["name"] in members
    )
    return "".join([result.stdout, "# The workspace's own packages\n", *pins])


def main(argv: list[str]) -> int:
    """Print the constraints file of the named workspace; the exit code."""
    if len(argv) != 1:
        print("usage: export_lock_constraints.py <workspace>", file=sys.stderr)
        return 2
    try:
        text = export_constraints(Path(argv[0]))
    except ExportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
