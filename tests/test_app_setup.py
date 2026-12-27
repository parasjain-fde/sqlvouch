"""Settings anywhere in the project that change how psycopg sends or reads values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import ClientCursor, errors
from psycopg.types.numeric import FloatLoader

import databases as db
from conftest import Project, Report

# --- text that may not fit, with plain psycopg ---


def plain(project: Project, query: str, arguments: str, values: str, before: str = "") -> Report:
    return project.check(
        "import datetime\nfrom typing import Optional\nimport psycopg\n"
        f"{before}\ndef work(conn, {arguments}):\n    conn.execute({query!r}, {values})\n"
    )


@pytest.mark.parametrize(
    ("query", "kind"),
    [
        ("SELECT id FROM users WHERE now()::date > %s", "date"),
        ("SELECT id FROM users WHERE now() > %s", "timestamp with time zone"),
        ("SELECT id FROM users WHERE gen_random_uuid() = %s", "uuid"),
        ("SELECT id FROM users WHERE (id = 1) = %s", "boolean"),
        ("SELECT id FROM users WHERE interval '1 day' > %s", "interval"),
        ("SELECT %s::jsonb AS x", "jsonb"),
    ],
)
def test_text_for_another_type_is_not_sure(project: Project, query: str, kind: str) -> None:
    report = plain(project, query, "a: str", "(a,)")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["type-unchecked"])
    assert report.only["findings"][0]["message"].endswith(f"whether it fits {kind}")


@pytest.mark.parametrize(
    ("query", "arguments", "values"),
    [
        ("SELECT id FROM users WHERE name = %s", "a: str", "(a,)"),
        ("SELECT id FROM users WHERE id = %s", "a: int", "('5',)"),
        ("SELECT id FROM users WHERE now()::date > %s", "a: datetime.date", "(a,)"),
        ("SELECT id FROM users WHERE now()::date > %s", "a", "(a,)"),
    ],
    ids=["text column", "a number as text", "a real date", "no type visible"],
)
def test_plain_calls_that_still_pass(project: Project, query: str, arguments: str, values: str) -> None:
    assert plain(project, query, arguments, values).only["status"] == "pass"


def test_wrong_type_in_a_later_row_is_found(project: Project) -> None:
    report = project.check(
        "import psycopg\n\ndef work(cur, a):\n"
        "    cur.executemany('UPDATE users SET name = name WHERE id = %s', [(a,), ('abc',)])\n"
    )
    assert report.codes() == ["type-mismatch"]
    assert "(row 2)" in report.only["findings"][0]["message"]


# --- ClientCursor ---

CLIENT_CURSORS = [
    "import psycopg\n\ndef cursor(conn):\n    return psycopg.ClientCursor(conn)\n",
    "from psycopg import ClientCursor as C\n",
    "import psycopg\n\ndef connect():\n    return psycopg.connect(cursor_factory=psycopg.ClientCursor)\n",
    "import psycopg\n\nclass Mine(psycopg.AsyncClientCursor):\n    pass\n",
]
# Each of these works with ClientCursor and fails with a normal cursor.
ONLY_CLIENT: list[tuple[str, str, str, tuple[Any, ...]]] = [
    ("SELECT %s IS NULL", "a: str", "(a,)", ("a",)),
    ("SELECT date %s AS x", "a: str", "(a,)", ("2026-01-01",)),
    ("SELECT id + %s AS x FROM users GROUP BY id + %s", "a: int", "(a, a)", (1, 1)),
]


@pytest.mark.parametrize(("query", "arguments", "values", "real"), ONLY_CLIENT, ids=[c[0] for c in ONLY_CLIENT])
def test_what_only_client_cursor_accepts(
    project: Project, limited_password: str, query: str, arguments: str, values: str, real: tuple[Any, ...]
) -> None:
    with db.connect(db.TEST_DB) as conn:
        ClientCursor(conn).execute(query.encode(), real)
        with pytest.raises(errors.Error):
            conn.execute(query.encode(), real)

    assert plain(project, query, arguments, values).exit_code == 1

    project.write(CLIENT_CURSORS[0], "setup/db.py")
    report = plain(project, query, arguments, values)
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "unchecked", ["depends-on-cursor"])
    assert "ClientCursor (setup/db.py:4)" in report.only["findings"][0]["message"]


@pytest.mark.parametrize("source", CLIENT_CURSORS)
def test_client_cursor_is_recognised(project: Project, source: str) -> None:
    project.write(source, "db.py")
    assert plain(project, "SELECT %s IS NULL", "a: str", "(a,)").codes() == ["depends-on-cursor"]


def test_client_cursor_in_the_same_file(project: Project) -> None:
    report = plain(project, "SELECT %s IS NULL", "a: str", "(a,)", before="from psycopg import ClientCursor\n")
    assert report.codes() == ["depends-on-cursor"]


def test_client_cursor_can_send_none(project: Project, limited_password: str) -> None:
    query = "SELECT id FROM users WHERE %(a)s IS NULL OR id = %(a)s"
    with db.connect(db.TEST_DB) as conn:
        ClientCursor(conn).execute(query.encode(), {"a": None})
    before = plain(project, query, "a: Optional[int]", "{'a': a}")
    project.write(CLIENT_CURSORS[0], "db.py")
    after = plain(project, query, "a: Optional[int]", "{'a': a}")
    assert (before.codes(), after.codes()) == (["fails-for-none"], ["depends-on-cursor"])
    assert after.only["findings"][0]["level"] == "unchecked"


@pytest.mark.parametrize(
    ("query", "arguments", "values", "code"),
    [
        ("SELECT nme FROM users WHERE id = %s", "a: int", "(a,)", "unknown-column"),
        ("SELECT id FROM usrs WHERE id = %s", "a: int", "(a,)", "unknown-table"),
        ("SELECT id FROM users WHERE id = nofunction(%s)", "a: int", "(a,)", "unknown-function"),
        ("SELECT id FROM users WHRE id = %s", "a: int", "(a,)", "syntax-error"),
        ("SELECT id FROM users WHERE id = %s", "a: str", "(a,)", "type-mismatch"),
        ("SELECT id FROM users WHERE id IN %s", "a: list[int]", "(a,)", "syntax-error"),
        ("SELECT id FROM users WHERE id = %s", "a: int", "(a, a)", "wrong-value-count"),
        ("SELECT name, count(*) FROM users", "a", "()", "invalid-query"),
    ],
)
def test_client_cursor_does_not_hide_other_mistakes(
    project: Project, query: str, arguments: str, values: str, code: str
) -> None:
    project.write(CLIENT_CURSORS[0], "db.py")
    report = plain(project, query, arguments, values)
    assert (report.exit_code, report.codes()) == (1, [code])


def test_client_cursor_does_not_change_the_helpers(project: Project, limited_password: str) -> None:
    """They always use a normal cursor."""
    from sqlvouch import fetch_all

    with db.connect(db.TEST_DB, cursor_factory=ClientCursor) as conn, pytest.raises(errors.IndeterminateDatatype):
        fetch_all(conn, "SELECT :a IS NULL AS x", a="a")
    project.write(CLIENT_CURSORS[0], "db.py")
    report = project.check(
        "from sqlvouch import fetch_all\n\ndef work(conn, a: str):\n    return fetch_all(conn, 'SELECT :a IS NULL AS x', a=a)\n"
    )
    assert (report.exit_code, report.codes()) == (1, ["unknown-value-type"])


# --- register_loader ---


def total(project: Project, hint: str, before: str = "", query: str = "SELECT total FROM orders") -> Report:
    return project.check(
        "from dataclasses import dataclass\nfrom decimal import Decimal\nimport psycopg\nfrom sqlvouch import fetch_all\n"
        f"{before}\n@dataclass\nclass Row:\n    total: {hint}\n\n"
        f"def work(conn):\n    return fetch_all(conn, {query!r}, returns=Row)\n"
    )


def test_loader_really_changes_what_arrives(limited_password: str) -> None:
    from sqlvouch import fetch_one

    with db.connect(db.TEST_DB) as conn:
        conn.adapters.register_loader("numeric", FloatLoader)
        assert type(fetch_one(conn, "SELECT 1.5 AS x", returns=float)) is float


@pytest.mark.parametrize(
    "line",
    [
        "conn.adapters.register_loader('numeric', FloatLoader)",
        "psycopg.adapters.register_loader('numeric', FloatLoader)",
        "conn.adapters.register_loader(1700, FloatLoader)",
        "conn.adapters.register_loader(oid='numeric', loader=FloatLoader)",
        "conn.adapters.register_loader(name, FloatLoader)",
        "add = conn.adapters.register_loader",
    ],
)
@pytest.mark.parametrize("hint", ["float", "Decimal"])
def test_loader_in_another_file_makes_the_type_unsure(project: Project, line: str, hint: str) -> None:
    """Also for Decimal: with the loader it no longer arrives as Decimal, so a pass would be wrong."""
    project.write(f"import psycopg\n\ndef prepare(conn, name, FloatLoader):\n    {line}\n", "setup/db.py")
    report = total(project, hint)
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["type-unchecked"])
    assert "setup/db.py:4" in report.only["findings"][0]["message"]


def test_loader_in_the_same_file_and_a_single_type(project: Project) -> None:
    setup = "psycopg.adapters.register_loader('numeric', object)\n"
    assert total(project, "float", before=setup).codes() == ["type-unchecked"]
    report = project.check(
        f"import psycopg\nfrom sqlvouch import fetch_all\n{setup}\n"
        "def work(conn):\n    return fetch_all(conn, 'SELECT total FROM orders', returns=float)\n"
    )
    assert report.codes() == ["type-unchecked"]


def test_loader_also_changes_lists(project: Project) -> None:
    setup = "psycopg.adapters.register_loader('numeric', object)\n"
    report = total(project, "Optional[list[float]]", "from typing import Optional\n" + setup, "SELECT ARRAY[total] AS total FROM orders")
    assert (report.exit_code, report.codes()) == (0, ["type-unchecked"])


@pytest.mark.parametrize("name", ["int4", "integer", "date"])
def test_loader_for_another_type_hides_nothing(project: Project, name: str) -> None:
    project.write(f"def prepare(conn, loader):\n    conn.adapters.register_loader('{name}', loader)\n", "db.py")
    assert total(project, "float").codes() == ["result-type-mismatch"]
    whole = total(project, "str", query="SELECT id AS total FROM orders")
    assert whole.codes() == (["result-type-mismatch"] if name == "date" else ["type-unchecked"])


def test_loader_hides_no_other_mistakes(project: Project) -> None:
    project.write("def prepare(conn, loader):\n    conn.adapters.register_loader('text', loader)\n", "db.py")
    report = total(project, "str", query="SELECT email AS total FROM users")
    assert (report.exit_code, sorted(report.codes())) == (1, ["result-can-be-empty", "type-unchecked"])
    assert total(project, "str", query="SELECT name FROM users").codes() == ["result-columns-mismatch"]


# --- the password ---


def test_password_file_is_used(
    project: Project, limited_password: str, tmp_path_factory: pytest.TempPathFactory
) -> None:
    file: Path = tmp_path_factory.mktemp("login") / "pgpass"
    file.write_text(f"{db.HOST}:{db.PORT}:*:{db.LIMITED}:{limited_password}\n", encoding="utf-8")
    file.chmod(0o600)
    project.monkeypatch.delenv("PGPASSWORD", raising=False)
    project.monkeypatch.setenv("PGPASSFILE", str(file))
    project.monkeypatch.setenv("DATABASE_URL", db.url(db.TEST_DB, db.LIMITED))
    report = project.check_query("SELECT id FROM users")
    assert report.only["status"] == "pass"
