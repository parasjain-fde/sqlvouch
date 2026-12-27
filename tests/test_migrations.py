"""The example in ``examples/migrations``: its saved results are still true."""

from __future__ import annotations

import re

import run_migrations as example

README = (example.HERE / "README.md").read_text(encoding="utf-8")
SAVED = (example.HERE / "results.md").read_text(encoding="utf-8")


def test_results_are_still_the_same(limited_password: str) -> None:
    """Does everything again, on new copies. ``limited_password`` keeps two test runs apart."""
    results = example.examine_all()
    assert [r for r in results if r.before.error] == []
    assert example.summary(results) in SAVED
    # Not the messages of PostgreSQL: they may differ between versions.
    now = [(str(r.line), r.query, r.verdict, r.changed) for r in results]
    rows = re.findall(r"^\| (\d+) \| (\w+) \| (.*) \| ([a-z, ]+) \|$", SAVED, re.MULTILINE)
    assert now == [(line, query, verdict, "**another result**" in rest) for line, query, rest, verdict in rows]
    with example.connect("postgres") as conn:
        left = conn.execute("SELECT 1 FROM pg_database WHERE starts_with(datname, %s)", (example.PREFIX,)).fetchall()
    assert left == []


def test_readme_shows_the_saved_numbers() -> None:
    [total] = re.findall(r"^\| \*\*Total\*\* \| (.+) \|$", SAVED, re.MULTILINE)
    queries, *numbers = total.split(" | ")
    table = README.split("## Results")[1].split("\n## ")[0]
    shown = re.findall(r"^\| .+ \| (\d+)(?: of (\d+))? \|$", table, re.MULTILINE)
    assert [number for number, _ in shown] == numbers
    assert shown[0][1] == queries == "90"
