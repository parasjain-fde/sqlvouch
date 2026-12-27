"""The README and the documents: their examples are run, their links work, and their numbers are the measured ones."""

from __future__ import annotations

import doctest
import json
import re
import struct
from pathlib import Path
from typing import Any

import pytest

import databases as db
import sqlvouch
from conftest import Project

ROOT = Path(__file__).parent.parent
DOCUMENTS = [
    "README.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "docs/checking.md",
    "docs/helpers.md",
    "docs/passwords.md",
    "examples/README.md",
    "examples/migrations/README.md",
    "examples/migrations/results.md",
]
REPOSITORY = "https://github.com/parasjain-fde/sqlvouch"
RAW = "https://raw.githubusercontent.com/parasjain-fde/sqlvouch/main/"


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def block(name: str, language: str) -> str:
    """The first code block in this language."""
    found = re.search(rf"^```{language}\n(.*?)^```$", read(name), re.DOTALL | re.MULTILINE)
    assert found, f"{name} has no {language} block"
    return found[1]


def without_database(report: str) -> str:
    return re.sub(r"Checked against .*?\. No query", "Checked against X. No query", report).strip()


@pytest.mark.parametrize(("document", "file"), [("README.md", "orders.py"), ("docs/checking.md", "app.py")])
def test_example_prints_what_the_document_shows(document: str, file: str, project: Project) -> None:
    project.write(block(document, "python"), file)
    exit_code, out, _ = project.run()
    assert exit_code == 1
    assert without_database(out) == without_database(block(document, "text"))


def test_json_example(project: Project) -> None:
    project.write(block("README.md", "python"), "orders.py")
    real, shown = json.loads(project.run("--format", "json")[1]), json.loads(block("docs/checking.md", "json"))
    assert {**real, "database": ""} == {**shown, "database": ""}


def test_readme_table_shows_real_messages() -> None:
    table = read("README.md").split("## What it finds")[1].split("\n## ")[0]
    messages = re.findall(r"\| `([^`]+)` \|$", table, re.MULTILINE)
    assert len(messages) == 6
    printed = [line.split("  ", 1)[-1] for line in block("docs/checking.md", "text").splitlines()]
    assert [m for m in messages if m not in printed] == []


def test_readme_helper_example(limited_password: str) -> None:
    [code] = re.findall(r"^```python\n(from sqlvouch.*?)^```$", read("README.md"), re.DOTALL | re.MULTILINE)
    names: dict[str, Any] = {}
    exec(code, names)
    with db.connect(db.TEST_DB) as conn:
        assert names["get_user"](conn, 1) == {"id": 1, "name": "Asha"}


def test_settings_example(project: Project) -> None:
    project.write(block("docs/checking.md", "toml"), "pyproject.toml")
    for folder in ("old", "scripts/tmp"):
        project.write('import psycopg\npsycopg.connect("").execute("SELECT nme FROM users")\n', f"{folder}/app.py")
    report = project.check_folder()
    assert (report.results, report.skipped_folders) == ([], ["old", "scripts/tmp"])


@pytest.mark.parametrize("document", ["docs/helpers.md", "docs/checking.md"])
def test_python_sessions(document: str, limited_password: str) -> None:
    sessions = "\n".join(re.findall(r"^```pycon\n(.*?)^```$", read(document), re.DOTALL | re.MULTILINE))
    with db.connect(db.TEST_DB) as conn:
        names: dict[str, Any] = {"conn": conn, "database_url": db.url(db.TEST_DB), "__name__": "__main__"}
        test = doctest.DocTestParser().get_doctest(sessions, names, document, document, 0)
        assert len(test.examples) >= 4
        result = doctest.DocTestRunner().run(test)
        conn.rollback()
    assert result.failed == 0


@pytest.mark.parametrize("document", DOCUMENTS)
def test_links_point_to_real_files(document: str) -> None:
    links = re.findall(r"\]\(([^)\s]+)\)", read(document))
    if document == "README.md":  # PyPI shows it too, and cannot follow links inside the repository
        assert [link for link in links if not link.startswith("https://")] == []
    for link in links:
        target, _, heading = link.partition("#")
        for start in (f"{REPOSITORY}/blob/main/", RAW):
            if target.startswith(start):
                target = str(ROOT / target[len(start) :])
        if target.startswith("https://"):
            continue
        path = (ROOT / document).parent / target
        assert path.is_file(), link
        if heading:
            headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
            assert heading in [h.lower().replace(" ", "-") for h in headings], link


def test_badge_shows_the_supported_python_versions() -> None:
    versions = re.findall(r'"Programming Language :: Python :: (3\.\d+)"', read("pyproject.toml"))
    assert f"python-{versions[0]}%20to%20{versions[-1]}-" in read("README.md")


def test_picture_holds_nothing_but_the_picture() -> None:
    data = (ROOT / "docs" / "workflow.png").read_bytes()
    kinds, place = set(), 8
    while place < len(data):
        (size,) = struct.unpack(">I", data[place : place + 4])
        kinds.add(data[place + 4 : place + 8])
        place += size + 12
    assert kinds == {b"IHDR", b"IDAT", b"IEND"}


def test_readme_shows_the_measured_results() -> None:
    """The numbers are copied by hand from RESULTS.md, which must be measured again for each version."""
    readme, results = read("README.md"), read("RESULTS.md")
    assert f"sqlvouch {sqlvouch.__version__}," in results

    def numbers(pattern: str) -> list[str]:
        found = re.search(pattern, readme)
        assert found, pattern
        return list(found.groups())

    caught, broken = numbers(r"were caught \| (\d+) of (\d+) \|")
    [unsure], [missed] = numbers(r'as "not sure" \| (\d+) \|'), numbers(r"were missed \| (\d+) \|")
    alarms, working = numbers(r"wrongly reported as errors \| (\d+) of (\d+) \|")
    assert f"**Caught:** {caught} of {broken} " in results
    assert f"**Missed:** {missed} fail but got a full pass. For {unsure} more," in results
    assert f"**False alarms:** {alarms} of {working} " in results
    hard = (
        r"Another (\d+) cases were written by hand\. .*? caught (\d+), missed (\d+), gave (\d+) false alarms, "
        r'was "not sure" about (\d+) and rightly passed (\d+)'
    )
    total, caught, missed, alarms, unsure, right = numbers(hard)
    counts = f"{caught} caught, {missed} missed, {alarms} false alarms, {unsure} not sure, {right} rightly passed"
    assert f"({total}): {counts}" in results
