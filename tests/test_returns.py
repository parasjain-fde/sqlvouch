"""Acceptance tests for Level 3: `returns=`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

import databases as db
from conftest import Project, Report
from sqlvouch import fetch_one
from steps import step_4

pytestmark = step_4


def check_returns(project: Project, query: str, fields: str) -> Report:
    """Check a query whose result is declared as a dataclass with these fields."""
    body = "".join(f"    {field.strip()}\n" for field in fields.split(","))
    return project.check(
        "from __future__ import annotations\n"
        "from dataclasses import dataclass\n"
        "from sqlvouch import fetch_all\n\n"
        f"@dataclass\nclass Row:\n{body}\n"
        f"def get(conn):\n    return fetch_all(conn, {query!r}, returns=Row)\n"
    )


def test_matching_dataclass_passes(project: Project) -> None:
    report = check_returns(project, "SELECT id, name, email FROM users", "id: int, name: str, email: str | None")
    assert (report.exit_code, report.only["status"]) == (0, "pass")


@pytest.mark.parametrize(
    ("query", "fields", "code"),
    [
        ("SELECT total FROM orders", "total: str", "result-type-mismatch"),
        ("SELECT email FROM users", "email: str", "result-can-be-empty"),
        (
            "SELECT u.id, o.user_id FROM users u LEFT JOIN orders o ON o.user_id = u.id",
            "id: int, user_id: int",
            "result-can-be-empty",
        ),
        ("SELECT id, name FROM users", "id: int, email: str", "result-columns-mismatch"),
    ],
    ids=["numeric as str", "nullable column", "left join", "other columns"],
)
def test_wrong_dataclass_fails(project: Project, query: str, fields: str, code: str) -> None:
    report = check_returns(project, query, fields)
    assert (report.exit_code, report.codes()) == (1, [code])


def test_empty_values_removed_by_where_are_not_an_error(project: Project) -> None:
    """The catalogue says email can be empty, but this query never returns an empty one."""
    report = check_returns(project, "SELECT email FROM users WHERE email IS NOT NULL", "email: str")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["emptiness-unknown"])


def test_enum_result_is_type_unchecked(empty_project: Project, login: dict[str, Any]) -> None:
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url("sv_night_ward", **login))
    report = check_returns(empty_project, "SELECT triage FROM admission", "triage: str")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["type-unchecked"])


def test_count_is_never_empty(project: Project) -> None:
    report = project.check(
        "from sqlvouch import fetch_one\n\n"
        "def get(conn):\n    return fetch_one(conn, 'SELECT count(*) FROM users', returns=int)\n"
    )
    assert (report.exit_code, report.only["status"]) == (0, "pass")


@dataclass
class User:
    id: int
    name: str


def test_results_arrive_in_the_declared_type(login: dict[str, Any]) -> None:
    with db.connect(db.TEST_DB, **login) as conn:
        assert fetch_one(conn, "SELECT id, name FROM users WHERE id = :id", returns=User, id=1) == User(1, "Asha")
        assert fetch_one(conn, "SELECT count(*) FROM users", returns=int) == 3
