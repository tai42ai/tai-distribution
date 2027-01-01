"""Tests for export_lock_constraints, on a small workspace with a committed lock.

`uv export --frozen` reads the lock alone, so no test touches the network.
"""

from __future__ import annotations

import pytest

import export_lock_constraints as export

PYPROJECT = """\
[project]
name = "acme-root"
version = "1.0.0"
requires-python = ">=3.13"
dependencies = ["acme-member"]

[dependency-groups]
dev = ["pluggy"]

[tool.uv.workspace]
members = ["member"]

[tool.uv.sources]
acme-member = { workspace = true }
"""

LOCK = """\
version = 1
revision = 3
requires-python = ">=3.13"

[manifest]
members = ["acme-member", "acme-root"]

[[package]]
name = "acme-member"
version = "2.0.0"
source = { editable = "member" }
dependencies = [{ name = "colorama", marker = "sys_platform == 'win32'" }]

[package.optional-dependencies]
extra = [{ name = "idna" }]

[package.metadata]
requires-dist = [
    { name = "colorama", marker = "sys_platform == 'win32'" },
    { name = "idna", marker = "extra == 'extra'" },
]
provides-extras = ["extra"]

[[package]]
name = "acme-root"
version = "1.0.0"
source = { virtual = "." }
dependencies = [{ name = "acme-member" }]

[package.dev-dependencies]
dev = [{ name = "pluggy" }]

[package.metadata]
requires-dist = [{ name = "acme-member", editable = "member" }]

[package.metadata.requires-dev]
dev = [{ name = "pluggy" }]

[[package]]
name = "colorama"
version = "0.4.6"
source = { registry = "https://pypi.org/simple" }

[[package.wheels]]
url = "https://files.example/colorama-0.4.6-py3-none-any.whl"
hash = "sha256:4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6"

[[package]]
name = "idna"
version = "3.10"
source = { registry = "https://pypi.org/simple" }

[[package.wheels]]
url = "https://files.example/idna-3.10-py3-none-any.whl"
hash = "sha256:946d195a0d259cbba61165e88e65941f16e9b36ea6ddb97f00452bae8b1287d3"

[[package]]
name = "pluggy"
version = "1.6.0"
source = { registry = "https://pypi.org/simple" }

[[package.wheels]]
url = "https://files.example/pluggy-1.6.0-py3-none-any.whl"
hash = "sha256:e920276dd6813095e9377c0bc5566d94c932c33b27a3e3945d8389c374dd4746"
"""


def test_export_holds_the_locked_packages_and_the_members_versions(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    (tmp_path / "uv.lock").write_text(LOCK)
    assert export.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert [line for line in out.splitlines() if not line.startswith("#")] == [
        "colorama==0.4.6 ; sys_platform == 'win32'",
        "idna==3.10",
        "acme-member==2.0.0",
        "acme-root==1.0.0",
    ]
    assert str(tmp_path) not in out


def test_a_workspace_without_a_lock_raises(tmp_path):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    with pytest.raises(export.ExportError, match="uv export"):
        export.export_constraints(tmp_path)
    assert not (tmp_path / "uv.lock").exists()


def test_main_reports_a_failed_export(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    assert export.main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error: uv export" in captured.err
