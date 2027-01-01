"""Tests for derive_constraints, through a fake `importlib.metadata.distributions`."""

from __future__ import annotations

import pytest

import derive_constraints as derive


class _FakeDist:
    def __init__(self, name: str | None, version: str):
        self.metadata = {"Name": name}
        self.version = version


def _patch_distributions(monkeypatch, dists):
    monkeypatch.setattr(derive.metadata, "distributions", lambda: iter(dists))


def test_emit_from_venv_lists_every_distribution_sorted(monkeypatch):
    _patch_distributions(
        monkeypatch,
        [
            _FakeDist("tai42-kit", "6.0.1"),
            _FakeDist("pydantic", "2.9.0"),
            _FakeDist("tai42-contract", "14.0.0"),
            _FakeDist("packaging", "24.0"),
        ],
    )
    assert derive.emit_from_venv() == [
        "packaging==24.0",
        "pydantic==2.9.0",
        "tai42-contract==14.0.0",
        "tai42-kit==6.0.1",
    ]


def test_emit_from_venv_normalizes_name(monkeypatch):
    _patch_distributions(
        monkeypatch,
        [_FakeDist("tai42_storage_local", "1.1.14"), _FakeDist("Jinja2", "3.1.6")],
    )
    assert derive.emit_from_venv() == ["jinja2==3.1.6", "tai42-storage-local==1.1.14"]


def test_emit_from_venv_none_installed_raises(monkeypatch):
    _patch_distributions(monkeypatch, [])
    with pytest.raises(derive.DeriveError, match="no distribution is installed"):
        derive.emit_from_venv()


def test_emit_from_venv_nameless_distribution_raises(monkeypatch):
    _patch_distributions(monkeypatch, [_FakeDist(None, "1.0.0")])
    with pytest.raises(derive.DeriveError, match="without a name"):
        derive.emit_from_venv()


def test_emit_from_venv_missing_version_raises(monkeypatch):
    _patch_distributions(monkeypatch, [_FakeDist("tai42-contract", "")])
    with pytest.raises(derive.DeriveError, match="without a version"):
        derive.emit_from_venv()


def test_emit_from_venv_conflicting_versions_raise(monkeypatch):
    _patch_distributions(
        monkeypatch,
        [_FakeDist("tai42-contract", "14.0.0"), _FakeDist("tai42-contract", "13.2.0")],
    )
    with pytest.raises(derive.DeriveError, match="two versions"):
        derive.emit_from_venv()


def test_main_prints_the_lines(monkeypatch, capsys):
    _patch_distributions(monkeypatch, [_FakeDist("tai42-contract", "14.0.0")])
    assert derive.main() == 0
    assert capsys.readouterr().out == "tai42-contract==14.0.0\n"


def test_main_reports_a_failure(monkeypatch, capsys):
    _patch_distributions(monkeypatch, [])
    assert derive.main() == 1
    assert "error:" in capsys.readouterr().err
