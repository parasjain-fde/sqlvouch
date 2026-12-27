"""Everything that is specific to PostgreSQL. Other databases will get their own module."""

from __future__ import annotations

import os
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, Optional

import psycopg
from psycopg import pq
from psycopg.conninfo import conninfo_to_dict

from sqlvouch.results import Finding, Level, SetupError
from sqlvouch.sqltext import Converted, Token, name_at, names_in, tokenize

LOCK_TIMEOUT_MS = 5_000
STATEMENT_TIMEOUT_MS = 15_000
CONNECT_TIMEOUT_S = 10

ADDRESS_HELP = "It should look like postgresql://user@localhost/app."

_CODES = {"42601": "syntax-error", "42702": "ambiguous-column"}
# PostgreSQL says these when it cannot match types. Without the values, that may be a false alarm.
_TYPE_ERRORS = {"42P18", "42P08", "42725", "42804", "42883"}


@dataclass(frozen=True)
class Problem:
    """What PostgreSQL said about one query, and where in the original text."""

    finding: Finding
    position: Optional[int] = None


@dataclass(frozen=True)
class _ServerError:
    state: str
    message: str
    position: Optional[int]
    source: str


class Postgres:
    """A connection that only ever prepares queries. It never runs them."""

    def __init__(self, address: str) -> None:
        try:
            settings = conninfo_to_dict(address)
        except psycopg.Error:
            # The driver's message can repeat the address, so it is not shown.
            extra = " Remove the part after the + sign." if "+" in address.split("://")[0] else ""
            raise SetupError(f"The database address is not valid. {ADDRESS_HELP}{extra}") from None
        options: dict[str, Any] = {"client_encoding": "utf8", "application_name": "sqlvouch"}
        if "connect_timeout" not in settings:
            options["connect_timeout"] = CONNECT_TIMEOUT_S
        problem = None
        try:
            self._conn = psycopg.connect(address, autocommit=True, prepare_threshold=None, **options)
        except (psycopg.Error, UnicodeError) as error:
            problem = _without_password(str(error), settings)
        if problem is not None:  # raised here, so the driver's error is not attached to ours
            raise SetupError(f"Could not connect to the database. {problem}")
        version = self._conn.info.server_version
        self.description = f'PostgreSQL {version // 10000}.{version % 10000}, database "{self._conn.info.dbname}"'

    def close(self) -> None:
        self._conn.close()

    def check(self, query: Converted, created: Collection[str]) -> Optional[Problem]:
        """Ask PostgreSQL to prepare the query. ``created``: names that the project's own SQL creates."""
        try:
            error = self._prepare(query.sql)
            return None if error is None else self._explain(error, query, created)
        except psycopg.OperationalError:
            raise SetupError("The connection to the database was lost.") from None

    def _prepare(self, sql: str) -> Optional[_ServerError]:
        raw = self._conn.pgconn
        try:
            # A transaction of its own, so one bad query cannot affect the next.
            self._run(
                "BEGIN READ ONLY;"
                f"SET LOCAL lock_timeout = {int(LOCK_TIMEOUT_MS)};"
                f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_MS)}"
            )
            result = raw.prepare(b"", sql.encode())
            if result.status == pq.ExecStatus.COMMAND_OK:
                return None

            def field(which: pq.DiagnosticField) -> str:
                return (result.error_field(which) or b"").decode("utf-8", "replace")

            position = field(pq.DiagnosticField.STATEMENT_POSITION)
            return _ServerError(
                field(pq.DiagnosticField.SQLSTATE),
                field(pq.DiagnosticField.MESSAGE_PRIMARY),
                int(position) - 1 if position else None,
                field(pq.DiagnosticField.SOURCE_FUNCTION),
            )
        finally:
            self._run("ROLLBACK")

    def _run(self, command: str) -> None:
        result = self._conn.pgconn.exec_(command.encode())
        if result.status != pq.ExecStatus.COMMAND_OK:
            raise psycopg.OperationalError("connection lost")

    # --- turning PostgreSQL's answer into a finding ---

    def _explain(self, error: _ServerError, query: Converted, created: Collection[str]) -> Problem:
        tokens = tokenize(query.sql)
        name = name_at(tokens, error.position) if error.position is not None else ()
        if name and name[-1] not in error.message:
            name = ()  # the error is about something else near this place, so use PostgreSQL's own words
        code, level, message = self._describe(error, name, tokens, query, created)
        position = None if error.position is None else query.original_position(error.position)
        return Problem(Finding(code, level, message), position)

    def _describe(
        self, error: _ServerError, name: tuple[str, ...], tokens: Sequence[Token], query: Converted,
        created: Collection[str],
    ) -> tuple[str, Level, str]:  # fmt: skip
        state = error.state
        message = error.message
        for number, written in enumerate(query.written, 1):
            message = message.replace(f'"${number}"', f'"{written}"')

        if state == "55P03":
            return "table-locked", "unchecked", "a table is locked by someone else, so this was not checked"
        if state == "57014":
            return "database-too-slow", "unchecked", "the database took too long to answer"
        if state == "42501":
            return "no-permission", "unchecked", f"this database user may not look at it: {message}"
        if state == "42P01" and name and error.source == "parserOpenTable":
            return self._unknown_table(name, created)
        if state == "42P01":
            return "unknown-table", "error", message
        if state == "42703" and name:
            return self._unknown_column(name[-1], tokens, created)
        if state == "42703":
            return "unknown-column", "error", message
        if state == "42883" and name:
            answer = self._unknown_function(name, created)
            if answer:
                return answer
        if state in _TYPE_ERRORS:
            if query.written or any(t.kind == "dollar" for t in tokens):
                return "unknown-value-type", "unchecked", f"this depends on the types of the values: {message}"
            return "wrong-types", "error", message
        if state in _CODES:
            return _CODES[state], "error", message
        if state[:2] in ("42", "22", "3F", "0A"):
            return "invalid-query", "error", message
        return "database-problem", "unchecked", f"the database could not check this: {message}"

    def _unknown_table(self, name: tuple[str, ...], created: Collection[str]) -> tuple[str, Level, str]:
        shown = ".".join(name)
        if name[-1] in created:
            return "created-by-project", "unchecked", f'table "{shown}" is created by your own code, so it is not in this database yet'  # fmt: skip
        if len(name) == 1:
            schemas = self._column(
                """SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                   WHERE c.relname = %s AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname !~ '^pg_' ORDER BY 1""",
                (name[0],),
            )
            if schemas:
                return "other-schema", "unchecked", _in_other_schema("table", name[0], schemas)
            known = self._column(
                "SELECT relname FROM pg_class WHERE relkind IN ('r', 'p', 'v', 'm', 'f') AND pg_table_is_visible(oid)"
                " AND relnamespace <> 'pg_catalog'::regnamespace",
                (),
            )
        else:
            known = [
                f"{name[-2]}.{table}"
                for table in self._column(
                    """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm', 'f')""",
                    (name[-2],),
                )
            ]
        return "unknown-table", "error", f'table "{shown}" does not exist{_did_you_mean(shown, known)}'

    def _unknown_column(
        self, name: str, tokens: Sequence[Token], created: Collection[str]
    ) -> tuple[str, Level, str]:
        used = names_in(tokens)
        for table in used:
            if table[-1] in created:
                return "created-by-project", "unchecked", f'column "{name}" may belong to "{table[-1]}", which your own code creates'  # fmt: skip
        columns = self._column(
            """SELECT DISTINCT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE a.attnum > 0 AND NOT a.attisdropped AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                 AND ((pg_table_is_visible(c.oid) AND c.relname = ANY(%s)) OR n.nspname || '.' || c.relname = ANY(%s))
               ORDER BY 1""",
            ([t[0] for t in used if len(t) == 1], [".".join(t[:2]) for t in used if len(t) > 1]),
        )
        return "unknown-column", "error", f'column "{name}" does not exist{_did_you_mean(name, columns)}'

    def _unknown_function(self, name: tuple[str, ...], created: Collection[str]) -> Optional[tuple[str, Level, str]]:
        """``None`` if the function exists, so the problem is the types of its arguments."""
        shown = ".".join(name)
        if name[-1] in created:
            return "created-by-project", "unchecked", f'function "{shown}" is created by your own code'
        rows = self._conn.execute(
            """SELECT n.nspname, pg_function_is_visible(p.oid) FROM pg_proc p
               JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.proname = %s""",
            (name[-1],),
        ).fetchall()
        if len(name) > 1:
            rows = [(schema, True) for schema, _ in rows if schema == name[-2]]
        if any(visible for _, visible in rows):
            return None
        if rows:
            return "other-schema", "unchecked", _in_other_schema("function", name[-1], sorted({r[0] for r in rows}))
        return "unknown-function", "error", f'function "{shown}" does not exist'

    def _column(self, query: str, values: tuple[object, ...]) -> list[str]:
        return [row[0] for row in self._conn.execute(query.encode(), values)]


def _in_other_schema(what: str, name: str, schemas: Sequence[str]) -> str:
    places = " and ".join(f'"{s}"' for s in schemas)
    word = "schema" if len(schemas) == 1 else "schemas"
    return (
        f'{what} "{name}" was not found under that name, but it exists in {word} {places}. '
        f"This is fine if your app sets search_path; otherwise write {schemas[0]}.{name}"
    )


def _did_you_mean(wrong: str, known: Sequence[str]) -> str:
    by_lower = {k.lower(): k for k in known}
    close = get_close_matches(wrong.lower(), by_lower, n=1, cutoff=0.7)
    if not close:
        return ""
    right = by_lower[close[0]]
    quotes = "" if right == right.lower() else " Names with capital letters need double quotes in SQL."
    return f'. Did you mean "{right}"?{quotes}'


def _without_password(message: str, settings: dict[str, Any]) -> str:
    secrets = [str(s) for s in (settings.get("password"), os.environ.get("PGPASSWORD")) if s]
    if any(s in message for s in secrets):
        return "Check the address, the user and the password."
    return " ".join(message.split())
