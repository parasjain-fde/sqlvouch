"""Acceptance tests for Level 1: `sqlvouch check` on code that does not use sqlvouch.

Sections 4 and 5 of the brief. Every test runs as the owner and as the read-only user.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

import pytest

import databases as db
from conftest import Project
from sqlvouch import check_sql


def rows() -> list[Any]:
    with db.connect(db.TEST_DB) as conn:
        return [
            conn.execute("SELECT * FROM users ORDER BY id").fetchall(),
            conn.execute("SELECT * FROM orders ORDER BY id").fetchall(),
        ]


# --- errors in the SQL -------------------------------------------------------


def test_correct_query_passes(project: Project) -> None:
    report = project.check_query("SELECT id, name FROM users WHERE id = %s", ", (1,)")
    assert report.exit_code == 0
    assert report.only["status"] == "pass"


@pytest.mark.parametrize(
    "query", ["SELECT totl FROM orders", "UPDATE orders SET totl = 1 WHERE id = 1"], ids=["select", "update"]
)
def test_misspelled_column_suggests_the_right_name(project: Project, query: str) -> None:
    report = project.check_query(query)
    assert report.exit_code == 1
    assert report.codes() == ["unknown-column"]
    message = report.only["findings"][0]["message"]
    assert "totl" in message and 'Did you mean "total"?' in message


def test_misspelled_table_fails(project: Project) -> None:
    report = project.check_query("SELECT id FROM usrs")
    assert (report.exit_code, report.codes()) == (1, ["unknown-table"])


def test_syntax_error_fails(project: Project) -> None:
    report = project.check_query("SELECT id FROM users WHERE")
    assert (report.exit_code, report.codes()) == (1, ["syntax-error"])


@pytest.mark.parametrize(
    ("query", "args"),
    [
        ("SELECT id FROM users WHERE id = %s AND name = %s", ", (1,)"),
        ("SELECT id FROM users WHERE id = %s", ", (1, 2)"),
    ],
    ids=["too few", "too many"],
)
def test_wrong_number_of_values_fails(project: Project, query: str, args: str) -> None:
    report = project.check_query(query, args)
    assert (report.exit_code, report.codes()) == (1, ["wrong-value-count"])


def test_wrong_value_name_fails(project: Project) -> None:
    report = project.check_query("SELECT id FROM users WHERE id = %(user_id)s", ", {'userid': 1}")
    assert (report.exit_code, report.codes()) == (1, ["wrong-value-name"])


def test_correct_value_name_passes(project: Project) -> None:
    report = project.check_query("SELECT id FROM users WHERE id = %(user_id)s", ", {'user_id': 1}")
    assert (report.exit_code, report.only["status"]) == (0, "pass")


@pytest.mark.parametrize(
    ("rows_to_insert", "expected"),
    [("[('Asha', 'a@example.com'), ('Ravi', None)]", (0, [])), ("[('Asha',)]", (1, ["wrong-value-count"]))],
    ids=["right", "too few"],
)
def test_executemany_checks_each_row_of_values(
    project: Project, rows_to_insert: str, expected: tuple[int, list[str]]
) -> None:
    before = rows()
    report = project.check(
        "import psycopg\n\ndef work(cur):\n"
        f"    cur.executemany('INSERT INTO users (name, email) VALUES (%s, %s)', {rows_to_insert})\n"
    )
    assert (report.exit_code, report.codes()) == expected
    assert rows() == before


@pytest.mark.parametrize("method", ["execute", "fetch", "fetchrow", "fetchval"])
@pytest.mark.parametrize(
    ("query", "values", "expected"),
    [
        ("SELECT id FROM orders WHERE id = $1", "1", (0, [])),
        ("SELECT totl FROM orders WHERE id = $1", "1", (1, ["unknown-column"])),
        ("SELECT id FROM orders WHERE id = $1 AND user_id = $2", "1", (1, ["wrong-value-count"])),
        ("SELECT id FROM orders WHERE id = $1", "1, 2", (1, ["wrong-value-count"])),
    ],
    ids=["right", "misspelled column", "too few", "too many"],
)
def test_asyncpg_calls_are_checked(
    project: Project, method: str, query: str, values: str, expected: tuple[int, list[str]]
) -> None:
    report = project.check(
        f"import asyncpg\n\nasync def work(conn):\n    return await conn.{method}({query!r}, {values})\n"
    )
    assert (report.exit_code, report.codes()) == expected


def test_all_broken_queries_are_reported_and_do_not_affect_each_other(project: Project) -> None:
    report = project.check(
        "import psycopg\n"
        "def work(conn):\n"
        "    conn.execute('SELECT totl FROM orders')\n"
        "    conn.execute('SELECT id FROM orders')\n"
        "    conn.execute('SELECT id FROM usrs')\n"
        "    conn.execute('SELECT nme FROM users')\n"
    )
    assert report.exit_code == 1
    assert [(r["line"], r["status"]) for r in report.results] == [(3, "fail"), (4, "pass"), (5, "fail"), (6, "fail")]


# --- things that must not be reported as errors ------------------------------


def test_execute_on_something_else_is_ignored(project: Project) -> None:
    report = project.check("def work(robot):\n    robot.execute('move the arm left')\n")
    assert (report.exit_code, report.results) == (0, [])


def test_misspelled_first_word_is_listed(project: Project) -> None:
    report = project.check_query("SELCT id FROM users")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["looks-like-sql"])


def test_misspelled_first_word_outside_a_database_call_is_not_listed(project: Project) -> None:
    report = project.check("import psycopg\nNOTE = 'SELCT id FROM users'\nprint('SELCT id FROM users')\n")
    assert (report.exit_code, report.results) == (0, [])


def test_query_built_at_runtime_is_unchecked(project: Project) -> None:
    report = project.check("import psycopg\ndef work(conn, table):\n    conn.execute(f'SELECT id FROM {table}')\n")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["built-at-runtime"])


def test_type_postgres_cannot_work_out_is_unchecked(project: Project) -> None:
    """This runs in psycopg when `a` is a number, so calling it an error would be a false alarm."""
    report = project.check_query("SELECT id FROM users WHERE (%s IS NULL OR id = %s)", ", (a, a)")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["unknown-value-type"])


@pytest.mark.parametrize(
    ("driver", "query"),
    [("psycopg2", "SELECT id FROM users WHERE id IN %s"), ("sqlite3", "SELECT id FROM users WHERE id = ?")],
)
def test_other_drivers_are_unchecked(project: Project, driver: str, query: str) -> None:
    report = project.check(f"import {driver}\n\ndef work(cur, a):\n    cur.execute({query!r}, (a,))\n")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["other-driver"])


def test_schema_change_is_unchecked(project: Project) -> None:
    report = project.check_query("ALTER TABLE no_such_table ADD COLUMN x int")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["statement-not-checkable"])


def test_ignore_comment_is_listed_but_not_an_error(project: Project) -> None:
    report = project.check(
        "import psycopg\ndef work(conn):\n    conn.execute('SELECT totl FROM orders')  # sqlvouch: ignore\n"
    )
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "ignored", [])


# --- statements that change data ---------------------------------------------


@pytest.mark.parametrize(
    "query", ["UPDATE users SET name = 'x' WHERE id = 1", "DELETE FROM orders WHERE id = 1"], ids=["update", "delete"]
)
def test_changes_are_checked_but_never_run(project: Project, query: str) -> None:
    before = rows()
    report = project.check_query(query)
    assert (report.exit_code, report.only["status"]) == (0, "pass")
    assert rows() == before


@pytest.mark.parametrize("query", ["DELETE FROM orders", "UPDATE orders SET total = 0"], ids=["delete", "update"])
def test_no_where_is_a_warning(project: Project, query: str) -> None:
    before = rows()
    report = project.check_query(query)
    assert (report.exit_code, report.codes()) == (0, ["no-where"])
    assert report.only["findings"][0]["level"] == "warning"
    assert rows() == before


# --- the report and the command ----------------------------------------------


def test_text_report_shows_file_line_and_unchecked_count(project: Project) -> None:
    project.write(
        "import psycopg\n"
        "def work(conn, table):\n"
        "    conn.execute('SELECT totl FROM orders')\n"
        "    conn.execute(f'SELECT id FROM {table}')\n"
    )
    exit_code, out, _ = project.run()
    assert exit_code == 1
    assert 'app.py:3  column "totl" does not exist. Did you mean "total"?' in out
    assert "1 unchecked" in out


def test_json_report(project: Project) -> None:
    project.write("import psycopg\ndef work(conn):\n    conn.execute('SELECT totl FROM orders')\n")
    exit_code, out, _ = project.run("--format", "json")
    report = json.loads(out)
    assert exit_code == 1
    assert report["summary"] == {"pass": 0, "partial": 0, "fail": 1, "unchecked": 0, "ignored": 0, "warnings": 0}
    (result,) = report["results"]
    assert (result["file"], result["line"], result["status"]) == ("app.py", 3, "fail")
    (finding,) = result["findings"]
    assert (finding["code"], finding["level"]) == ("unknown-column", "error")


def test_missing_database_address_says_what_to_type(empty_project: Project) -> None:
    empty_project.write("import psycopg\n")
    exit_code, out, err = empty_project.run()
    assert exit_code == 2
    assert "DATABASE_URL" in out + err and "postgresql://" in out + err


def test_password_is_not_shown_when_connection_fails(empty_project: Project) -> None:
    # Nothing listens on port 1. The random password has a character that URLs must encode.
    random_part = secrets.token_hex(8)
    encoded = f"{random_part}%40x"
    empty_project.monkeypatch.setenv("DATABASE_URL", f"postgresql://someone:{encoded}@127.0.0.1:1/app")
    empty_project.write("import psycopg\ndef work(conn):\n    conn.execute('SELECT 1')\n")
    exit_code, out, err = empty_project.run()
    assert exit_code == 2
    assert random_part not in out + err


def test_check_sql_returns_structured_results(database_url: str) -> None:
    assert check_sql("SELECT id FROM users", database_url).status == "pass"
    result = check_sql("SELECT totl FROM orders", database_url)
    assert result.status == "fail"
    assert [f.code for f in result.findings] == ["unknown-column"]
