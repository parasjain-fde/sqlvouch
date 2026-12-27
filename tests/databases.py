"""The databases the tests use, all on this computer."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import psycopg
from psycopg import sql

HOST = "127.0.0.1"
PORT = int(os.environ.get("PGPORT", "5432"))
ADMIN = os.environ.get("PGUSER", "postgres")
LIMITED = "sqlvouch_limited"
TEST_DB = "sqlvouch_test"
PRACTICE_DBS = sorted("sv_" + p.stem[3:] for p in (Path(__file__).parent.parent / "testbeds").glob("0*.sql"))


def url(db: str, user: str = ADMIN, password: Optional[str] = None) -> str:
    """The admin password is never put in a URL. The driver reads PGPASSWORD by itself."""
    login = quote(user, safe="") + (":" + quote(password, safe="") if password else "")
    return f"postgresql://{login}@{HOST}:{PORT}/{db}"


def connect(db: str, user: str = ADMIN, password: Optional[str] = None, **options: Any) -> psycopg.Connection[Any]:
    return psycopg.connect(url(db, user, password), **options)


def prepare_limited_user(admin: psycopg.Connection[Any], password: str) -> None:
    """Create the user if it is missing, and give it this run's password."""
    if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (LIMITED,)).fetchone():
        admin.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(LIMITED)))
    # Only a hash is sent, so the password cannot end up in the server's log.
    hashed = admin.pgconn.encrypt_password(password.encode(), LIMITED.encode(), b"scram-sha-256").decode()
    admin.execute(
        sql.SQL(
            "ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD {}"
        ).format(sql.Identifier(LIMITED), sql.Literal(hashed))
    )
    # PostgreSQL lets every user create temporary tables. This blocks that by default.
    admin.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(LIMITED)))


def grant_read_access(db: str) -> None:
    """Let the limited user connect and read. Grants only what is missing, and nothing else."""
    who = sql.Identifier(LIMITED)
    with connect(db, autocommit=True) as conn:
        granted = conn.execute(
            """SELECT 1 FROM pg_database d, aclexplode(d.datacl) a
               WHERE d.datname = current_database() AND a.grantee = %s::regrole AND a.privilege_type = 'CONNECT'""",
            (LIMITED,),
        ).fetchone()
        if not granted:
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db), who))
        for (schema,) in conn.execute(
            """SELECT nspname FROM pg_namespace
               WHERE nspname NOT LIKE 'pg\\_%%' AND nspname <> 'information_schema'
                 AND NOT has_schema_privilege(%s, oid, 'USAGE')""",
            (LIMITED,),
        ).fetchall():
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), who))
        for schema, table in tables(conn):
            name = sql.Identifier(schema, table)
            readable = conn.execute(
                "SELECT has_table_privilege(%s, %s, 'SELECT')", (LIMITED, name.as_string(conn))
            ).fetchone()
            if readable != (True,):
                conn.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(name, who))


def tables(conn: psycopg.Connection[Any]) -> list[tuple[str, str]]:
    """Every table, partition, view and materialized view that is not part of PostgreSQL itself."""
    return conn.execute(
        """SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE c.relkind IN ('r', 'p', 'v', 'm') AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
           ORDER BY 1, 2"""
    ).fetchall()
