"""Acceptance tests for Level 2: `:name` values, the three helpers and value types."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import psycopg
import pytest

import databases as db
from conftest import Project, Report
from sqlvouch import ResultError, execute, fetch_all, fetch_one
from sqlvouch.checker import check_call
from sqlvouch.postgres import Postgres
from sqlvouch.scanner import scan_source

QUERY = "SELECT id, name, email FROM users WHERE id = :user_id"
IMPORTS = """from __future__ import annotations
import datetime as dt
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional, Union, List
from uuid import UUID
import psycopg
from sqlvouch import execute, fetch_all, fetch_one
"""


def helper_call(query: str, hint: str, value: str = "user_id") -> str:
    return (
        "from sqlvouch import fetch_one\n\n"
        f"def get(conn, user_id: {hint}):\n"
        f"    return fetch_one(conn, {query!r}, user_id={value})\n"
    )


def check_helper(project: Project, query: str, arguments: str = "", values: str = "", helper: str = "fetch_all") -> Report:
    comma = ", " if values else ""
    return project.check(
        f"{IMPORTS}\ndef work(conn, {arguments}):\n    return {helper}(conn, {query!r}{comma}{values})\n"
    )


def check_plain(project: Project, query: str, arguments: str, values: str) -> Report:
    return project.check(f"{IMPORTS}\ndef work(conn, {arguments}):\n    conn.execute({query!r}, {values})\n")


@pytest.fixture
def conn(limited_password: str) -> Iterator[psycopg.Connection[Any]]:
    with db.connect(db.TEST_DB) as connection:
        yield connection
        connection.rollback()


# --- from the brief ----------------------------------------------------------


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


# --- the helpers: mistakes found before anything is sent -----------------------


def untouched(conn: psycopg.Connection[Any]) -> bool:
    return conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


@pytest.mark.parametrize("helper", [fetch_one, fetch_all, execute])
@pytest.mark.parametrize(
    ("query", "values", "words"),
    [
        (QUERY, {}, ["missing", "user_id"]),
        (QUERY, {"user_id": 1, "nme": "x"}, ["nme"]),
        ("SELECT id FROM users WHERE id = %s", {}, ["%s", ":name"]),
        ("SELECT id FROM users WHERE id = %(user_id)s", {"user_id": 1}, ["%(user_id)s", ":user_id"]),
        ("SELECT id FROM users WHERE id = $1", {}, ["$1", ":name"]),
        ("SELECT id FROM users WHERE id = :returns", {}, ["returns", "rename"]),
        ("SELECT id FROM users WHERE id = :returns", {"returns": 1}, ["returns", "rename"]),
    ],
)
def test_mistakes_in_the_call_are_found_before_sending(
    conn: psycopg.Connection[Any], helper: Callable[..., Any], query: str, values: dict[str, Any], words: list[str]
) -> None:
    with pytest.raises(ValueError) as error:
        helper(conn, query, **values)
    assert all(word in str(error.value) for word in words), error.value
    assert untouched(conn)


def test_values_may_be_called_conn_and_query(conn: psycopg.Connection[Any], project: Project) -> None:
    query = "SELECT :conn::int AS a, :query::text AS b"
    assert fetch_one(conn, query, conn=1, query="x") == {"a": 1, "b": "x"}
    assert check_helper(project, query, "a: int", "conn=a, query='x'").only["status"] == "pass"


def test_wrong_kind_of_connection_is_named() -> None:
    with pytest.raises(TypeError, match="psycopg 3"):
        fetch_one(object(), "SELECT 1 AS a")  # type: ignore[call-overload]


def test_percent_signs_need_no_doubling(conn: psycopg.Connection[Any]) -> None:
    assert fetch_all(conn, "SELECT name, 7 % 4 AS n FROM users WHERE name LIKE 'A%' AND id = :a", a=1) == [
        {"name": "Asha", "n": 3}
    ]
    assert fetch_all(conn, "SELECT name FROM users WHERE name LIKE 'A%'") == [{"name": "Asha"}]


def test_execute_returns_zero_when_there_is_no_count(conn: psycopg.Connection[Any]) -> None:
    assert execute(conn, "CREATE TEMP TABLE scratch (id int)") == 0


# --- the helpers: mistakes found after the statement has run -------------------

LATE_MISTAKES: list[tuple[Callable[..., Any], str, str]] = [
    (fetch_one, "UPDATE {} SET n = n + 1 RETURNING n", "more than one row"),
    (fetch_one, "UPDATE {} SET n = n + 1 WHERE n = 1 RETURNING n, n", "same name"),
    (fetch_all, "UPDATE {} SET n = n + 1 RETURNING n, n", "same name"),
    (fetch_one, "UPDATE {} SET n = n + 1", "returns no rows"),
    (fetch_all, "UPDATE {} SET n = n + 1", "returns no rows"),
]


@pytest.mark.parametrize(("helper", "statement", "words"), LATE_MISTAKES)
def test_late_mistakes_say_the_change_can_be_undone(
    conn: psycopg.Connection[Any], helper: Callable[..., Any], statement: str, words: str
) -> None:
    conn.execute("CREATE TEMP TABLE counter AS SELECT generate_series(1, 2) AS n")
    conn.commit()
    with pytest.raises(ResultError) as error:
        helper(conn, statement.format("counter"))
    assert words in str(error.value)
    assert "already run" in str(error.value) and "rollback()" in str(error.value)
    assert conn.execute("SELECT sum(n) FROM counter").fetchone() != (3,)  # it really did run
    conn.rollback()
    assert conn.execute("SELECT sum(n) FROM counter").fetchone() == (3,)  # and it can be undone


@pytest.mark.parametrize(("helper", "statement", "words"), LATE_MISTAKES)
def test_late_mistakes_say_when_the_change_is_already_saved(
    limited_password: str, helper: Callable[..., Any], statement: str, words: str
) -> None:
    with db.connect(db.TEST_DB, autocommit=True) as conn:
        conn.execute("CREATE TEMP TABLE counter AS SELECT generate_series(1, 2) AS n")
        with pytest.raises(ResultError) as error:
            helper(conn, statement.format("counter"))
        assert words in str(error.value)
        assert "already run" in str(error.value) and "saved" in str(error.value)
        assert "rollback()" not in str(error.value)
        assert conn.execute("SELECT sum(n) FROM counter").fetchone() != (3,)


# --- the checker finds the same mistakes ---------------------------------------


@pytest.mark.parametrize(
    ("helper", "query", "values", "code"),
    [
        ("fetch_one", QUERY, "", "wrong-value-name"),
        ("fetch_one", QUERY, "user_id=1, nme='x'", "wrong-value-name"),
        ("fetch_one", QUERY, "1", "wrong-value-name"),
        ("fetch_one", "SELECT id FROM users WHERE id = %s", "", "bad-placeholder"),
        ("fetch_one", "SELECT id FROM users WHERE id = %(a)s", "a=1", "bad-placeholder"),
        ("fetch_one", "SELECT id FROM users WHERE id = $1", "", "bad-placeholder"),
        ("execute", "DELETE FROM users WHERE id = :returns", "", "reserved-name"),
        ("fetch_all", "SELECT u.id, o.id FROM users u, orders o", "", "duplicate-column"),
        ("fetch_one", "UPDATE users SET name = 'x' WHERE id = 1", "", "returns-no-rows"),
        ("fetch_one", "SELECT nme FROM users WHERE id = :a", "a=1", "unknown-column"),
    ],
)
def test_checker_reports_mistakes_in_helper_calls(
    project: Project, helper: str, query: str, values: str, code: str
) -> None:
    report = check_helper(project, query, values=values, helper=helper)
    assert (report.exit_code, report.codes()) == (1, [code])


def test_hidden_values_in_a_helper_are_partly_checked(project: Project) -> None:
    report = check_helper(project, QUERY, "filters", "**filters")
    assert (report.only["status"], report.codes()) == ("partial", ["values-not-visible"])


def test_helper_is_found_under_another_name(project: Project) -> None:
    for code in (
        "from sqlvouch import fetch_all as rows\ndef f(c):\n    rows(c, 'SELECT nme FROM users')\n",
        "import sqlvouch as sv\ndef f(c):\n    sv.fetch_all(c, 'SELECT nme FROM users')\n",
    ):
        assert project.check(code).codes() == ["unknown-column"]


def test_other_function_called_execute_is_not_a_helper(project: Project) -> None:
    report = project.check("import sqlvouch\ndef execute(a, b):\n    pass\nexecute(1, 'SELECT nme FROM users')\n")
    assert report.results == []


@pytest.mark.parametrize("query", ["id IN :ids", "id NOT IN :ids"])
def test_in_with_a_list_gets_a_hint(project: Project, query: str) -> None:
    report = check_helper(project, f"SELECT id FROM users WHERE {query}", "ids: list[int]", "ids=ids")
    assert report.codes() == ["syntax-error"]
    expected = "<> ALL(:ids)" if "NOT" in query else "= ANY(:ids)"
    assert expected in report.only["findings"][0]["message"]


# --- value types ---------------------------------------------------------------

# arguments, query, a real value for each argument. Every one runs, so none may show an error.
CORRECT: list[tuple[str, str, dict[str, Any]]] = [
    ("a: int", "SELECT id FROM users WHERE id = :a", {"a": 1}),
    ("a: str", "SELECT id FROM users WHERE name LIKE 'A%' AND name = :a", {"a": "Asha"}),
    ("a: int", "SELECT 10 % :a AS x", {"a": 3}),
    ("a: int", "INSERT INTO users (name) VALUES (:a) RETURNING id", {"a": 5}),
    ("a: float", "INSERT INTO orders (user_id, total) VALUES (1, :a) RETURNING id", {"a": 1.5}),
    ("a: Decimal", "SELECT id FROM orders WHERE total > :a", {"a": Decimal("1.5")}),
    ("a: Decimal", "SELECT id FROM users WHERE id = :a", {"a": Decimal(1)}),
    ("a: list[int]", "SELECT id FROM users WHERE id = ANY(:a)", {"a": [1, 2]}),
    ("a: List[str]", "SELECT id FROM users WHERE name = ANY(:a)", {"a": ["Asha"]}),
    ("a: list[int]", "SELECT ARRAY[1, 2] @> :a AS x", {"a": [40000]}),
    ("a: str", "SELECT id FROM users WHERE now()::date > :a", {"a": "2026-01-01"}),
    ("a: str", "SELECT :a::jsonb AS x", {"a": '{"b": 1}'}),
    ("a: date", "SELECT now() > :a AS x", {"a": dt.date(2026, 1, 1)}),
    ("a: dt.datetime", "SELECT now() > :a AS x", {"a": dt.datetime(2026, 1, 1)}),
    ("a: timedelta", "SELECT now() - :a AS x", {"a": dt.timedelta(1)}),
    ("a: UUID", "SELECT :a = gen_random_uuid() AS x", {"a": uuid.UUID(int=1)}),
    ("a: bool", "SELECT :a AND true AS x", {"a": True}),
    ("a: int", "UPDATE users SET id = CASE WHEN id = 1 THEN :a ELSE :a END WHERE false RETURNING id", {"a": 1}),
    ("a: int", "SELECT id FROM users WHERE (:a IS NULL OR id = :a)", {"a": 1}),
    ("a: int | None", "SELECT id FROM users WHERE (:a::int IS NULL OR id = :a)", {"a": None}),
    ("a: Optional[int]", "SELECT id FROM users WHERE id = :a", {"a": None}),
    ("a: int", "SELECT left(name, :a) AS x FROM users", {"a": 2}),
    ("a: int, b: timedelta", "SELECT now() - :b AS x, left('abc', :a) AS y", {"a": 1, "b": dt.timedelta(1)}),
    ("a: int", "SELECT (ARRAY[1, 2, 3])[1 : :a] AS x, (ARRAY[1, 2, 3])[1:2] AS y", {"a": 2}),
    ("a: int", "WITH x AS (SELECT :a::int AS n) SELECT n FROM x", {"a": 2}),
    ("a: int", "SELECT id FROM users LIMIT :a", {"a": 2}),
    ("a: Union[int, str]", "SELECT id FROM users WHERE id = :a", {"a": 1}),
    ("आयु: int", "SELECT id FROM users WHERE id = :आयु", {"आयु": 1}),
]


@pytest.mark.parametrize(("arguments", "query", "values"), CORRECT)
def test_helper_calls_that_run_are_never_called_wrong(
    conn: psycopg.Connection[Any], project: Project, arguments: str, query: str, values: dict[str, Any]
) -> None:
    fetch_all(conn, query, **values)  # raises if the example itself is wrong
    report = check_helper(project, query, arguments, ", ".join(f"{n}={n}" for n in values))
    assert report.exit_code == 0, report.text
    assert {f["level"] for f in report.only["findings"]} <= {"unchecked"}, report.text


# arguments, query, a value of that type: every one fails in PostgreSQL, so each must be an error
WRONG: list[tuple[str, str, Any]] = [
    ("a: int", "SELECT id FROM users WHERE name = :a", 5),
    ("a: bool", "SELECT id FROM users WHERE id = :a", True),
    ("a: date", "SELECT id FROM users WHERE id = :a", dt.date(2026, 1, 1)),
    ("a: UUID", "SELECT id FROM users WHERE id = :a", uuid.UUID(int=1)),
    ("a: list[int]", "SELECT id FROM users WHERE id = :a", [1]),
    ("a: int", "SELECT id FROM users WHERE id = ANY(:a)", 1),
    ("a: str", "SELECT id FROM users WHERE id = :a", "abc"),
    ("a: list[str]", "SELECT id FROM users WHERE id = ANY(:a)", ["abc"]),
    ("a: Decimal", "SELECT left(name, :a) AS x FROM users", Decimal(1)),
]


@pytest.mark.parametrize(("arguments", "query", "value"), WRONG)
def test_wrong_types_are_reported(
    conn: psycopg.Connection[Any], project: Project, arguments: str, query: str, value: Any
) -> None:
    with pytest.raises(psycopg.Error):
        fetch_all(conn, query, a=value)
    report = check_helper(project, query, arguments, "a=a")
    assert (report.exit_code, report.codes()) == (1, ["type-mismatch"]), report.text
    message = report.only["findings"][0]["message"]
    assert ":a" in message and "crash" not in message
    plain = check_plain(project, query.replace(":a", "%s"), arguments, "(a,)")
    assert plain.codes() == ["type-mismatch"]


@pytest.mark.parametrize("value", ["'abc'", "'5.5'"])
def test_text_literal_that_is_not_a_whole_number_fails(project: Project, value: str) -> None:
    assert project.check(helper_call(QUERY, "int", value=value)).codes() == ["type-mismatch"]


@pytest.mark.parametrize(
    "body",
    ["a = int(a)", "a += 1", "for a in [1]: pass", "def inner():\n        nonlocal a\n        a = 1"],
)
def test_hint_of_a_changed_argument_is_not_trusted(project: Project, body: str) -> None:
    report = project.check(
        f"{IMPORTS}\ndef work(conn, a: str):\n    {body}\n"
        "    return fetch_all(conn, 'SELECT id FROM users WHERE id = :a', a=a)\n"
    )
    assert (report.exit_code, report.codes()) == (0, ["type-unchecked"])


def test_hint_with_a_name_that_means_something_else_is_not_trusted(project: Project) -> None:
    report = project.check(
        "from sqlvouch import fetch_all\nfrom shop import date\n\ndef work(conn, a: date):\n"
        "    return fetch_all(conn, 'SELECT id FROM users WHERE id = :a', a=a)\n"
    )
    assert report.codes() == ["type-unchecked"]


@pytest.mark.parametrize(
    "query", ["SELECT id FROM users WHERE (:a IS NULL OR id = :a)", "SELECT :a AS x, :a::int AS y"]
)
def test_optional_filter_that_fails_for_none_is_a_warning(
    conn: psycopg.Connection[Any], project: Project, query: str
) -> None:
    try:
        fetch_all(conn, query, a=None)
        fails = False
    except psycopg.Error:
        fails = True
    report = check_helper(project, query, "a: int | None", "a=a")
    assert report.exit_code == 0
    assert report.codes() == (["fails-for-none"] if fails else [])
    if fails:
        assert "::" in report.only["findings"][0]["message"]


def test_visible_types_settle_plain_queries_that_were_unchecked(project: Project) -> None:
    query = "SELECT id FROM users WHERE (%s IS NULL OR id = %s)"
    assert check_plain(project, query, "a: int", "(a, a)").only["status"] == "pass"
    assert check_plain(project, query, "a", "(a, a)").codes() == ["unknown-value-type"]


def test_plain_query_is_not_partial_only_because_a_type_is_hidden(project: Project) -> None:
    assert check_plain(project, "SELECT id FROM users WHERE id = %s", "a", "(a,)").only["status"] == "pass"


def test_types_of_every_row_in_executemany_are_checked(project: Project) -> None:
    code = "import psycopg\ndef work(cur):\n    cur.executemany('UPDATE users SET email = NULL WHERE id = %s', {})\n"
    assert project.check(code.format("[(1,), (2,)]")).only["status"] == "pass"
    assert project.check(code.format("[(1,), (True,)]")).codes() == ["type-mismatch"]


# --- comparing with what really happens ------------------------------------------

EXAMPLES: dict[str, list[Any]] = {
    "int": [1, 40000, 3_000_000_000],
    "float": [1.5, 2],
    "str": ["5", "abc", "2026-01-01", "true", str(uuid.UUID(int=1)), "{1}", "1 day", "08:30"],
    "bool": [True],
    "bytes": [b"x"],
    "Decimal": [Decimal("1.5")],
    "date": [dt.date(2026, 1, 1), dt.datetime(2026, 1, 1)],
    "datetime": [dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)],
    "timedelta": [dt.timedelta(1)],
    "UUID": [uuid.UUID(int=1)],
    "list[int]": [[1], [40000]],
    "list[str]": [["5"], ["abc"]],
}
COLUMN_TYPES = "smallint int bigint numeric real float8 text varchar bool date time timestamp timestamptz interval uuid jsonb bytea int[] text[]"  # fmt: skip
SHAPES = [
    "SELECT 1 AS x FROM t WHERE c = :a",
    "INSERT INTO t (c) VALUES (:a) RETURNING 1 AS x",
    "SELECT coalesce(c, :a) AS x FROM t",
    "SELECT 1 AS x FROM t WHERE c = ANY(:a)",
    "SELECT 1 AS x FROM t WHERE (:a IS NULL OR c = :a)",
    "SELECT c + :a AS x FROM t",
]


def test_checker_agrees_with_what_really_happens(limited_password: str) -> None:
    """Runs every type against every column type. Text is the one type where running can differ from checking."""
    false_alarms, missed, compared = [], [], 0
    with db.connect(db.TEST_DB) as conn:
        for column_type in COLUMN_TYPES.split(" "):
            # The checker has its own connection, so it sees the column as a cast instead of a table.
            conn.execute(f"CREATE TEMP TABLE t (c {column_type}) ON COMMIT DROP".encode())
            conn.execute("INSERT INTO t VALUES (NULL)")
            database = Postgres(db.url(db.TEST_DB))
            database._conn.execute(f"CREATE TEMP TABLE t (c {column_type})".encode())
            for shape in SHAPES:
                for hint, examples in EXAMPLES.items():
                    code = f"{IMPORTS}\ndef f(conn, a: {hint}):\n    fetch_all(conn, {shape!r}, a=a)\n"
                    result, _ = check_call(database, scan_source(code).calls[0], ())
                    works = [_runs(conn, shape, example) for example in examples]
                    compared += 1
                    case = f"{hint} / {column_type} / {shape}: {result.findings}"
                    text_for_number = hint in ("str", "list[str]") and "type-mismatch" in str(result)
                    if result.status == "fail" and any(works) and not text_for_number:
                        false_alarms.append(case)
                    if result.status == "pass" and not any(works):
                        missed.append(case)
            database.close()
            conn.rollback()
    assert compared == 19 * len(SHAPES) * len(EXAMPLES)
    assert (false_alarms, missed) == ([], [])


def _runs(conn: psycopg.Connection[Any], query: str, value: Any) -> bool:
    try:
        with conn.transaction(force_rollback=True):
            fetch_all(conn, query, a=value)
    except psycopg.Error:
        return False
    return True


@pytest.mark.parametrize(
    ("arguments", "query"),
    [
        ("a: int, b", "SELECT 1 AS x WHERE :a + :b = date '2026-01-02'"),  # b may be a date
        ("a: str", "SELECT :a::int AS x"),  # the developer asks for the change to a number
        ("a: str", "SELECT CAST(:a AS int) AS x"),
        ("a: dict", "SELECT '{}'::jsonb @> :a AS x"),
    ],
)
def test_unsure_cases_are_not_called_wrong(project: Project, arguments: str, query: str) -> None:
    names = [part.split(":")[0].strip() for part in arguments.split(",")]
    report = check_helper(project, query, arguments, ", ".join(f"{n}={n}" for n in names))
    assert report.exit_code == 0 and report.only["status"] in ("partial", "unchecked"), report.text


def test_list_that_changes_later_is_not_trusted(project: Project) -> None:
    code = "import psycopg\ndef f(conn):\n    a = ['x']\n    a[0] = '1'\n    conn.execute('SELECT id FROM users WHERE id = ANY(%s)', (a,))\n"
    assert project.check(code).only["status"] == "pass"


def test_wrong_row_in_executemany_is_named(project: Project) -> None:
    code = "import psycopg\ndef f(cur):\n    cur.executemany('UPDATE users SET email = NULL WHERE id = %s', [(1,), ('x',)])\n"
    assert "row 2" in project.check(code).only["findings"][0]["message"]


def test_star_import_and_named_query(project: Project) -> None:
    star = "from sqlvouch import *\ndef f(c):\n    fetch_all(c, 'SELECT nme FROM users')\n"
    assert project.check(star).codes() == ["unknown-column"]
    named = "from sqlvouch import fetch_all\ndef f(c):\n    fetch_all(c, query='SELECT id FROM users')\n"
    assert project.check(named).codes() == ["wrong-value-name"]


def test_late_mistake_inside_a_transaction_block_is_undone(limited_password: str) -> None:
    with db.connect(db.TEST_DB, autocommit=True) as conn:
        conn.execute("CREATE TEMP TABLE counter AS SELECT generate_series(1, 2) AS n")
        with pytest.raises(ResultError, match="not saved yet"), conn.transaction():
            fetch_one(conn, "UPDATE counter SET n = n + 1 RETURNING n")
        assert conn.execute("SELECT sum(n) FROM counter").fetchone() == (3,)
