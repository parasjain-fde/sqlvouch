"""Acceptance tests for finding SQL reliably and for avoiding false alarms."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any, Optional

import psycopg
import pytest

import databases as db
from conftest import Project
from sqlvouch import check_sql


# --- queries kept in variables -----------------------------------------------


def test_variable_set_once_is_followed(project: Project) -> None:
    report = project.check(
        "import psycopg\n"
        "QUERY = 'SELECT totl FROM orders'\n"
        "def one(conn):\n"
        "    conn.execute(QUERY)\n"
        "def two(conn):\n"
        "    q = 'SELECT nme ' + 'FROM users'\n"
        "    conn.execute(q)\n"
    )
    assert report.codes() == ["unknown-column", "unknown-column"]


@pytest.mark.parametrize(
    "body",
    [
        "    q = 'SELECT totl FROM orders'\n    q += extra\n",
        "    if extra:\n        q = 'SELECT totl FROM orders'\n    else:\n        q = extra\n",
        "    global q\n    q = extra\n",
    ],
    ids=["added to", "set twice", "changed as a global"],
)
def test_variable_that_changes_is_unchecked(project: Project, body: str) -> None:
    report = project.check(
        f"import psycopg\nq = 'SELECT totl FROM orders'\ndef work(conn, extra):\n{body}    conn.execute(q)\n"
    )
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["built-at-runtime"])


def test_argument_with_the_same_name_as_a_constant_is_not_confused(project: Project) -> None:
    report = project.check(
        "import psycopg\nq = 'SELECT totl FROM orders'\ndef work(conn, q):\n    conn.execute(q)\n"
    )
    assert report.codes() == ["built-at-runtime"]


@pytest.mark.parametrize(
    ("imports", "query"),
    [
        ("from queries import GET_USER", "GET_USER"),
        ("from .queries import GET_USER as q", "q"),
        ("import queries", "queries.GET_USER"),
        ("from app import queries", "queries.users.GET_USER"),
        ("from queries import *", "GET_USER"),
        ("from queries import GET_USER\nLATER = GET_USER", "LATER"),
    ],
)
def test_query_from_another_file_says_so(project: Project, imports: str, query: str) -> None:
    report = project.check(f"import psycopg\n{imports}\ndef work(conn):\n    conn.execute({query})\n")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["in-another-file"])
    assert "another file" in report.only["findings"][0]["message"]


@pytest.mark.parametrize("query", ["self.QUERY", "make()", "queries.make()", "conn.QUERY"])
def test_other_hidden_queries_do_not_blame_another_file(project: Project, query: str) -> None:
    report = project.check(f"import psycopg, queries\ndef work(self, conn, make):\n    conn.execute({query})\n")
    assert report.codes() == ["built-at-runtime"]


# --- calls that have nothing to do with a database ---------------------------


def test_hidden_text_is_listed_only_next_to_a_database_driver(project: Project) -> None:
    code = "def work(pool, job):\n    pool.execute(job)\n"
    without = project.check(code)
    assert (without.results, without.skipped_calls) == ([], 1)
    with_driver = project.check("import psycopg\n" + code)
    assert (with_driver.codes(), with_driver.skipped_calls) == (["built-at-runtime"], 0)


@pytest.mark.parametrize("words", ["select tool", "update display", "insert coin", "set speed 5", "move the arm left"])
def test_english_without_a_database_driver_is_skipped_and_counted(project: Project, words: str) -> None:
    report = project.check(f"def work(robot):\n    robot.execute({words!r})\n")
    assert (report.exit_code, report.results, report.skipped_calls) == (0, [], 1)


def test_sql_without_a_database_driver_is_checked(project: Project) -> None:
    report = project.check("def work(conn):\n    conn.execute('SELECT totl FROM orders')\n")
    assert (report.exit_code, report.codes()) == (1, ["unknown-column"])


def test_text_report_ends_with_the_number_of_skipped_calls(project: Project) -> None:
    project.write("def work(robot):\n    robot.execute('select tool')\n    robot.fetch('ball')\n")
    _, out, _ = project.run()
    assert "No SQL found" in out and "passed" not in out
    assert out.strip().splitlines()[-1] == "Skipped and not listed: 2 execute/fetch calls that do not look like SQL."


# --- values that cannot be seen ----------------------------------------------


def test_hidden_values_make_the_result_partial(project: Project) -> None:
    code = "import psycopg\ndef work(conn, params):\n    conn.execute({!r}, params)\n"
    report = project.check(code.format("SELECT id FROM users WHERE id = %s"))
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["values-not-visible"])
    report = project.check(code.format("SELECT nme FROM users WHERE id = %s"))
    assert (report.exit_code, report.only["status"]) == (1, "fail")


# --- tables that are missing for a good reason -------------------------------


def test_table_created_by_the_project_is_unchecked(project: Project) -> None:
    project.write("import psycopg\ndef make(conn):\n    conn.execute('CREATE TEMP TABLE staging (id int)')\n", "a.py")
    project.write("import psycopg\ndef use(conn):\n    conn.execute('SELECT id FROM staging')\n", "b.py")
    report = project.check_folder()
    assert report.exit_code == 0
    assert report.codes() == ["statement-not-checkable", "created-by-project"]


def test_table_in_another_schema_is_unchecked_and_the_schema_is_named(
    empty_project: Project, login: dict[str, Any]
) -> None:
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url("sv_deep_space", **login))
    report = empty_project.check_query("SELECT probe_code FROM telemetry")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["other-schema"])
    assert '"mission"' in report.only["findings"][0]["message"]


# --- statements --------------------------------------------------------------


@pytest.mark.parametrize(
    "statement", ["SET no_such_setting = 1", "COPY no_such_table FROM STDIN", "TRUNCATE orders", "BEGIN"]
)
def test_statements_that_always_prepare_are_unchecked(project: Project, statement: str) -> None:
    report = project.check_query(statement)
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["statement-not-checkable"])


@pytest.mark.parametrize(
    "query",
    [
        "UPDATE orders SET total = (SELECT max(id) FROM users WHERE id > 0)",
        "DELETE FROM orders -- WHERE id = 1",
        "UPDATE users SET name = 'WHERE'",
        "WITH gone AS (DELETE FROM orders RETURNING id) SELECT count(*) FROM gone WHERE id > 0",
        "WITH big AS (SELECT id FROM orders WHERE total > 5) DELETE FROM orders",
    ],
)
def test_where_in_the_wrong_place_does_not_count(project: Project, query: str) -> None:
    assert project.check_query(query).codes() == ["no-where"]


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id FROM orders FOR UPDATE",
        "INSERT INTO users (id, name) VALUES (1, 'x') ON CONFLICT (id) DO UPDATE SET name = 'x'",
        "WITH big AS (SELECT id FROM orders) DELETE FROM orders USING big WHERE big.id = orders.id",
    ],
)
def test_no_warning_when_nothing_is_missing(project: Project, query: str) -> None:
    assert project.check_query(query).only["status"] == "pass"


# --- the report --------------------------------------------------------------

LONG_QUERY = '''import psycopg
def work(conn, a):
    conn.execute("""
        SELECT id,
               totl
        FROM orders
        WHERE id = %s
    """, (a,)){comment}
'''


def test_result_line_counts_warnings(project: Project) -> None:
    project.write("import psycopg\ndef work(conn):\n    conn.execute('DELETE FROM orders')\n")
    assert "0 ignored, 1 warning." in project.run()[1]
    project.write("import psycopg\ndef work(conn):\n    conn.execute('SELECT 1')\n")
    assert "0 ignored, 0 warnings." in project.run()[1]


def test_line_number_is_the_line_of_the_wrong_word(project: Project) -> None:
    assert project.check(LONG_QUERY.format(comment="")).only["line"] == 5


def test_line_number_when_text_is_joined_from_parts(project: Project) -> None:
    report = project.check(
        "import psycopg\ndef work(conn):\n    conn.execute(\n        'SELECT id '\n        'FROM usrs'\n    )\n"
    )
    assert report.only["line"] == 5


def test_ignore_comment_works_on_the_last_line_of_the_call(project: Project) -> None:
    assert project.check(LONG_QUERY.format(comment="  # sqlvouch: ignore")).only["status"] == "ignored"


def test_ignore_text_inside_a_query_is_not_a_comment(project: Project) -> None:
    assert project.check_query("SELECT totl FROM orders -- # sqlvouch: ignore").exit_code == 1


def test_locked_table_is_unchecked_and_does_not_hang(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sqlvouch.postgres.LOCK_TIMEOUT_MS", 200)
    with db.connect(db.TEST_DB) as other:
        other.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
        report = project.check_query("SELECT id FROM orders")
        other.rollback()
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["table-locked"])


def test_unknown_setting_is_named(project: Project) -> None:
    project.write('[tool.sqlvouch]\nexlude = ["old"]\n', "pyproject.toml")
    exit_code, out, err = project.run()
    assert exit_code == 2
    assert "exlude" in out + err and "exclude" in out + err


# --- check_sql ---------------------------------------------------------------


@pytest.mark.parametrize("value", [":user_id", "%s", "%(user_id)s", "$1"])
def test_check_sql_accepts_every_value_style(database_url: str, value: str) -> None:
    assert check_sql(f"SELECT id FROM users WHERE id = {value}", database_url).status == "pass"
    broken = check_sql(f"SELECT nme FROM users WHERE id = {value}", database_url)
    assert [f.code for f in broken.findings] == ["unknown-column"]


def test_check_sql_does_not_guess_between_mixed_styles(database_url: str) -> None:
    result = check_sql("SELECT id FROM users WHERE id = %s AND name = :name", database_url)
    assert (result.status, [f.code for f in result.findings]) == ("unchecked", ["mixed-value-styles"])


def test_check_sql_leaves_other_colons_and_percent_signs_alone(database_url: str) -> None:
    query = "SELECT id::text, ':no' FROM users WHERE name LIKE 'A%' /* :no %s */ AND id = :user_id"
    assert check_sql(query, database_url).status == "pass"


# --- false alarms: PostgreSQL and psycopg decide what is correct --------------

CORRECT: list[tuple[str, Optional[str]]] = [
    ("SELECT 1", None),
    ("(SELECT id FROM users) UNION (SELECT id FROM orders)", None),
    ("  -- a comment first\n SELECT id FROM users;", None),
    ("VALUES (1), (2)", None),
    ("TABLE users", None),
    ("SELECT id FROM users WHERE name LIKE 'A%'", None),
    ("SELECT id FROM users WHERE name LIKE 'A%%' AND id = %s", "(1,)"),
    ("SELECT id % 2 FROM users", None),
    ("SELECT '%s' AS text_only FROM users", None),
    ("SELECT id FROM users WHERE id = ANY(%s)", "([1, 2],)"),
    ("SELECT id FROM users WHERE id = %(a)s OR id = %(a)s", "{'a': 1}"),
    ("SELECT id FROM users WHERE id = %(a)s", "{'a': 1, 'not_used': 2}"),
    ("SELECT id FROM users WHERE (%s IS NULL OR id = %s)", "(1, 1)"),
    ("SELECT %s + %s", "(1, 2)"),
    ("SELECT id FROM users ORDER BY CASE WHEN %s THEN %s ELSE id END", "(True, 1)"),
    ("SELECT generate_series(1, %s)", "(3,)"),
    ("SELECT id FROM users LIMIT %s OFFSET %s", "(1, 0)"),
    ("UPDATE users SET id = CASE WHEN id = 1 THEN %s ELSE %s END WHERE id < 0", "(1, 2)"),
    ("INSERT INTO orders (user_id, total) SELECT %s, %s WHERE false", "(1, 2)"),
    ("SELECT u.name, o.total FROM users u LEFT JOIN orders o ON o.user_id = u.id", None),
    ("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3) SELECT i FROM n", None),
    ("SELECT $body$ it's :fine %s $1 $body$, 'it''s', E'it\\'s'", None),
    ("MERGE INTO users u USING orders o ON u.id = o.id WHEN MATCHED AND false THEN DELETE", None),
    ("SELECT name FROM users WHERE name = 'आशा'", None),
]


@pytest.mark.parametrize(("query", "values"), CORRECT)
def test_queries_that_run_are_never_called_wrong(
    query: str, values: Optional[str], limited_password: str, empty_project: Project
) -> None:
    with db.connect(db.TEST_DB) as conn:
        conn.execute(query.encode(), eval(values) if values else None)  # raises if the example itself is wrong
        conn.rollback()
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url(db.TEST_DB))
    report = empty_project.check_query(query, f", {values}" if values else "")
    assert report.exit_code == 0, report.text
    assert not [f for f in report.only["findings"] if f["level"] == "error"]


WRONG: list[tuple[str, Optional[str], str]] = [
    ("SELECT id FROM users WHERE id = %s", None, "wrong-value-count"),
    ("SELECT id FROM users WHERE name LIKE 'A%' AND id = %s", "(1,)", "bad-placeholder"),
    ("SELECT id FROM users WHERE id = %s", "{'a': 1}", "wrong-value-name"),
    ("SELECT id FROM users WHERE id = %(a)s", "(1,)", "wrong-value-name"),
    ("SELECT id FROM users WHERE id IN %s", "((1, 2),)", "syntax-error"),
    ("SELECT lowr(name) FROM users WHERE id = %s", "(1,)", "unknown-function"),
    ("SELECT orders.id FROM users", None, "unknown-table"),
    ("SELECT id FROM users, orders", None, "ambiguous-column"),
    ("SELECT id FROM users WHERE id = 'abc'", None, "invalid-query"),
    ("SELECT id FROM users WHERE name = 5", None, "wrong-types"),
]


@pytest.mark.parametrize(("query", "values", "code"), WRONG)
def test_queries_that_fail_in_psycopg_are_reported(
    query: str, values: Optional[str], code: str, limited_password: str, empty_project: Project
) -> None:
    with db.connect(db.TEST_DB) as conn, pytest.raises((psycopg.Error, TypeError)):
        conn.execute(query.encode(), eval(values) if values else None)
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url(db.TEST_DB))
    report = empty_project.check_query(query, f", {values}" if values else "")
    assert (report.exit_code, report.codes()) == (1, [code])


def test_error_inside_a_row_value_is_not_blamed_on_another_name(database_url: str) -> None:
    result = check_sql("SELECT (x).nope FROM (SELECT u AS x FROM users u) s", database_url)
    assert [f.code for f in result.findings] == ["unknown-column"]
    assert "nope" in result.findings[0].message


def test_far_fetched_names_are_not_suggested(empty_project: Project, login: dict[str, Any]) -> None:
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url("sv_night_ward", **login))
    message = empty_project.check_query("SELECT id FROM payments").only["findings"][0]["message"]
    assert message == 'table "payments" does not exist'


def test_unusual_line_break_characters_do_not_move_the_line_number(project: Project) -> None:
    report = project.check("import psycopg\nx = 'a\u2028b\x0c'\ndef f(c):\n    c.execute('SELECT nme FROM users')\n")
    assert report.only["line"] == 4


def test_real_code_is_accepted_by_the_databases_it_was_written_for(
    empty_project: Project, limited_password: str
) -> None:
    """live.py talks to four databases. Each of its queries must be right in one of them."""
    live = Path(__file__).parent.parent / "testbeds" / "live.py"
    empty_project.write(live.read_text(encoding="utf-8"), "live.py")
    failed_everywhere: set[int] = set(range(17))
    for name in ("sv_online_store", "sv_retail_bank", "sv_monsoon_freight", "sv_night_ward"):
        empty_project.monkeypatch.setenv("DATABASE_URL", db.url(name))
        results = empty_project.check_folder().results
        assert len(results) == 17  # in the order of the file, because no two queries share lines
        failed_everywhere &= {i for i, r in enumerate(results) if r["status"] == "fail"}
    assert failed_everywhere == set()


@pytest.mark.parametrize(
    "address", ["postgresql+psycopg://me:{}@localhost/app", "postgresql://me:{}@localhost:port/app", "host=x pass={}"]
)
def test_password_is_not_shown_when_the_address_is_wrong(empty_project: Project, address: str) -> None:
    password = secrets.token_hex(8)
    empty_project.monkeypatch.setenv("DATABASE_URL", address.format(password))
    exit_code, out, err = empty_project.run()
    assert exit_code == 2
    assert err and password not in out + err
