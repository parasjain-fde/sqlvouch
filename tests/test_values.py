"""Acceptance tests for Level 2: `:name` values and the three helpers."""

from __future__ import annotations

from typing import Any

import pytest

import databases as db
from conftest import Project
from sqlvouch import execute, fetch_all, fetch_one
from steps import step_3

pytestmark = step_3

QUERY = "SELECT id, name, email FROM users WHERE id = :user_id"


def helper_call(query: str, hint: str, value: str = "user_id") -> str:
    return (
        "from sqlvouch import fetch_one\n\n"
        f"def get(conn, user_id: {hint}):\n"
        f"    return fetch_one(conn, {query!r}, user_id={value})\n"
    )


def test_named_value_passes_the_check_and_runs(project: Project, login: dict[str, Any]) -> None:
    report = project.check(helper_call(QUERY, "int"))
    assert (report.exit_code, report.only["status"]) == (0, "pass")
    with db.connect(db.TEST_DB, **login) as conn:
        assert fetch_one(conn, QUERY, user_id=1) == {"id": 1, "name": "Asha", "email": "asha@example.com"}


def test_wrong_type_hint_fails(project: Project) -> None:
    report = project.check(helper_call(QUERY, "str"))
    assert (report.exit_code, report.codes()) == (1, ["type-mismatch"])


def test_text_literal_that_is_a_number_passes(project: Project) -> None:
    """psycopg sends "5" as text and PostgreSQL reads it as a number, so this works."""
    report = project.check(helper_call(QUERY, "int", value="'5'"))
    assert (report.exit_code, report.only["status"]) == (0, "pass")


def test_value_without_a_visible_type_is_partly_checked(project: Project) -> None:
    report = project.check(helper_call(QUERY, "'SomethingElse'"))
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["type-unchecked"])


def test_enum_value_is_type_unchecked(empty_project: Project, login: dict[str, Any]) -> None:
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url("sv_night_ward", **login))
    report = empty_project.check(helper_call("SELECT admission_id FROM admission WHERE triage = :user_id", "str"))
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["type-unchecked"])


def test_colons_that_are_not_values_are_left_alone(login: dict[str, Any]) -> None:
    query = """SELECT ':a' AS "x:b", $$:c$$ AS d, '7'::int AS n /* :e */ FROM users WHERE id = :user_id -- :f"""
    with db.connect(db.TEST_DB, **login) as conn:
        assert fetch_one(conn, query, user_id=1) == {"x:b": ":a", "d": ":c", "n": 7}


def test_fetch_one_and_fetch_all(login: dict[str, Any]) -> None:
    with db.connect(db.TEST_DB, **login) as conn:
        assert fetch_one(conn, QUERY, user_id=99) is None
        assert fetch_all(conn, "SELECT id FROM users ORDER BY id") == [{"id": 1}, {"id": 2}, {"id": 3}]


def test_execute_returns_the_row_count_and_does_not_commit(limited_password: str) -> None:
    with db.connect(db.TEST_DB) as conn:
        assert execute(conn, "UPDATE orders SET total = total + 1 WHERE user_id = :user_id", user_id=1) == 2
        conn.rollback()
        assert fetch_one(conn, "SELECT total FROM orders WHERE id = 1 AND total = 250") is not None
