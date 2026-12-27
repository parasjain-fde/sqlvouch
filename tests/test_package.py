"""The package installs, imports, and does not pretend to work yet."""

import ast
from importlib.metadata import distribution, version
from pathlib import Path

import pytest

import sqlvouch

SOURCE = Path(sqlvouch.__file__).parent


def test_installed_version_matches() -> None:
    assert version("sqlvouch") == sqlvouch.__version__


def test_command_is_installed() -> None:
    found = [e.value for e in distribution("sqlvouch").entry_points if e.name == "sqlvouch"]
    assert found == ["sqlvouch.cli:main"]


def test_type_hints_are_shipped() -> None:
    assert (SOURCE / "py.typed").is_file()


@pytest.mark.parametrize("path", sorted(SOURCE.rglob("*.py")), ids=lambda p: p.name)
def test_source_uses_python_3_9_syntax(path: Path) -> None:
    ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))
