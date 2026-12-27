"""sqlvouch_limited can read every practice table, and can change nothing."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from psycopg import errors, sql

import databases as db

ALL_DBS = [db.TEST_DB, *db.PRACTICE_DBS]


@pytest.fixture(params=ALL_DBS)
def limited(request: pytest.FixtureRequest, limited_password: str) -> Iterator[psycopg.Connection[Any]]:
    """Logged in with the read-only default switched off, so only real permissions are tested.

    Everything is rolled back, in case a permission is wrong and a statement works.
    """
    with db.connect(request.param, db.LIMITED, limited_password, options="-c default_transaction_read_only=off") as conn:
        yield conn
        conn.rollback()


def refused(conn: psycopg.Connection[Any], statement: sql.Composed) -> None:
    with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
        conn.execute(statement)


def test_all_nine_practice_databases_are_covered() -> None:
    assert len(db.PRACTICE_DBS) == 9


def test_has_no_special_rights(limited: psycopg.Connection[Any]) -> None:
    row = limited.execute(
        """SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls,
                  (SELECT count(*) FROM pg_auth_members WHERE member = r.oid),
                  (SELECT count(*) FROM pg_class WHERE relowner = r.oid),
                  has_database_privilege(current_database(), 'CREATE')
           FROM pg_roles r WHERE rolname = current_user"""
    ).fetchone()
    assert row == (db.LIMITED, False, False, False, False, False, 0, 0, False)


def test_can_read_every_table(limited: psycopg.Connection[Any]) -> None:
    names = db.tables(limited)
    assert names
    for name in names:
        limited.execute(sql.SQL("SELECT * FROM {} LIMIT 1").format(sql.Identifier(*name)))


def test_cannot_write_to_any_table(limited: psycopg.Connection[Any]) -> None:
    names = db.tables(limited)
    assert names
    for name in names:
        table = sql.Identifier(*name)
        rights = limited.execute(
            "SELECT has_table_privilege(%s, 'INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')",
            (table.as_string(limited),),
        ).fetchone()
        assert rights == (False,), name


def test_real_writes_are_refused(limited: psycopg.Connection[Any]) -> None:
    ordinary = limited.execute(
        """SELECT n.nspname, c.relname, (SELECT attname FROM pg_attribute a WHERE a.attrelid = c.oid AND attnum = 1)
           FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE c.relkind IN ('r', 'p') AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'"""
    ).fetchall()
    assert ordinary
    for schema, name, column in ordinary:
        table, col = sql.Identifier(schema, name), sql.Identifier(column)
        refused(limited, sql.SQL("INSERT INTO {} DEFAULT VALUES").format(table))
        refused(limited, sql.SQL("UPDATE {} SET {} = DEFAULT WHERE false").format(table, col))
        refused(limited, sql.SQL("DELETE FROM {} WHERE false").format(table))
        refused(limited, sql.SQL("ALTER TABLE {} ADD COLUMN sqlvouch_probe int").format(table))


def test_cannot_create_tables_or_schemas(limited: psycopg.Connection[Any]) -> None:
    schemas = {schema for schema, _ in db.tables(limited)} | {"public"}
    for schema in schemas:
        refused(limited, sql.SQL("CREATE TABLE {} (id int)").format(sql.Identifier(schema, "sqlvouch_probe")))
    refused(limited, sql.SQL("CREATE SCHEMA {}").format(sql.Identifier("sqlvouch_probe")))


@pytest.mark.parametrize("name", ALL_DBS)
def test_temporary_tables_are_refused_by_default(name: str, limited_password: str) -> None:
    """PostgreSQL lets every user create temporary tables, so this relies on the read-only default."""
    with db.connect(name, db.LIMITED, limited_password) as conn:
        with pytest.raises(errors.ReadOnlySqlTransaction):
            conn.execute("CREATE TEMP TABLE sqlvouch_probe (id int)")
