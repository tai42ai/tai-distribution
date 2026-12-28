#!/usr/bin/env python3
"""Emit the installed environment as a pip/uv constraints file.

The image ships its versions as a constraints file and sets
`PIP_CONSTRAINT`/`UV_CONSTRAINT` to it, so every pip/uv-pip install into the
venv is held to them: a package that needs another version of anything the image
holds is refused loudly by the resolver instead of silently replacing it.

Every distribution of the running interpreter's environment becomes one sorted
`name==version` line. The Dockerfile runs this with the venv's interpreter after
the venv is copied in, so the file equals the installed versions by construction
in every build mode.

Every failure raises and exits non-zero: no distribution found, a distribution
without a name or a version, or one installed at two versions. Nothing is
skipped silently.
"""

from __future__ import annotations

import re
import sys
from importlib import metadata


class DeriveError(Exception):
    """A condition that cannot yield a valid constraint line."""


def _normalize(name: str) -> str:
    """PEP 503 name normalization, so a pin matches regardless of separator/case."""
    return re.sub(r"[-_.]+", "-", name).lower()


def emit_from_venv() -> list[str]:
    """One sorted `name==version` line per distribution of the environment."""
    pins: dict[str, str] = {}
    for dist in metadata.distributions():
        raw_name = dist.metadata["Name"]
        if not raw_name:
            raise DeriveError("a distribution is installed without a name")
        name = _normalize(raw_name)
        version = dist.version
        if not version:
            raise DeriveError(f"{name} is installed without a version")
        existing = pins.get(name)
        if existing is not None and existing != version:
            raise DeriveError(
                f"{name} is installed at two versions: {existing} and {version}"
            )
        pins[name] = version
    if not pins:
        raise DeriveError(
            "no distribution is installed in this environment; "
            "the constraints file would be empty"
        )
    return [f"{name}=={pins[name]}" for name in sorted(pins)]


def main() -> int:
    try:
        lines = emit_from_venv()
    except DeriveError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
