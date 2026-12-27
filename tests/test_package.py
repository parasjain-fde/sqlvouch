"""The package installs and imports, and its README tells the truth."""

import ast
import re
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


def test_readme_shows_the_measured_results() -> None:
    """The numbers are copied by hand from RESULTS.md, which must be measured again for each version."""
    root = Path(__file__).parent.parent
    readme, results = ((root / name).read_text(encoding="utf-8") for name in ("README.md", "RESULTS.md"))
    assert f"sqlvouch {sqlvouch.__version__}," in results

    def numbers(pattern: str, text: str) -> list[str]:
        found = re.search(pattern, text, re.DOTALL)
        assert found, pattern
        return list(found.groups())

    caught, broken, unsure, missed = numbers(
        r"\*\*(\d+) of (\d+)\*\* queries that fail were caught, (\d+) were .*?\*\*(\d+) were missed", readme
    )
    assert f"**Caught:** {caught} of {broken} " in results
    assert f"**Missed:** {missed} fail but got a full pass. For {unsure} more," in results
    alarms, working, text, rows = numbers(
        r"\*\*(\d+) of (\d+)\*\* queries that work got an error. In (\d+) of them .*? In the other (\d+),", readme
    )
    assert f"**False alarms:** {alarms} of {working} " in results
    assert re.search(rf"declared `str` .* \| {text} \|\n", results)
    assert re.search(rf"happened to fit \| {rows} \|\n", results)
    hard = r"wrote (\d+) difficult .*? missed (\d+) of them, gave (\d+) false alarms, was .not sure. about (\d+) and rightly passed (\d+)"
    total, missed, alarms, unsure, right = numbers(hard, readme)
    assert f"({total}): 0 caught, {missed} missed, {alarms} false alarms, {unsure} not sure, {right} rightly" in results
