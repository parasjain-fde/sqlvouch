"""Small helpers that run a query on the developer's own psycopg 3 connection.

They never open, commit or close the connection. ``conn`` and ``query`` are positional-only,
so values may be called ``:conn`` and ``:query``. ``returns`` is the only reserved name.

Some mistakes can only be seen in the result: two columns with the same name, no rows to read,
or more than one row in ``fetch_one``. **The statement has already run by then.** ``ResultError``
says whether its changes are saved or can still be undone with ``conn.rollback()``.
"""

from __future__ import annotations

import dataclasses
import inspect
import sys
import typing
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Optional, TypeVar, cast, overload
from uuid import UUID

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import TupleRow, tuple_row

from sqlvouch import sqltext

T = TypeVar("T")


_SINGLE_TYPES = (int, float, str, bool, bytes, Decimal, date, datetime, time, timedelta, UUID)


class ResultError(Exception):
    """The statement has already run, but its result cannot be returned safely."""


@overload
def fetch_one(conn: psycopg.Connection[Any], query: str, /, *, returns: type[T], **values: Any) -> Optional[T]: ...
@overload
def fetch_one(conn: psycopg.Connection[Any], query: str, /, **values: Any) -> Optional[dict[str, Any]]: ...
def fetch_one(conn: psycopg.Connection[Any], query: str, /, *, returns: Any = None, **values: Any) -> Any:
    """Return the only row as a dict, or ``None`` if there is none.

    ``returns``: a dataclass, or a single type such as ``int`` for a query with one column.
    With a single type, ``None`` means either no row or an empty value.
    Raises ``ResultError`` if there is more than one row. The statement has already run by then.
    """
    tokens = _check_call(conn, query, values)
    result = _Result(returns)
    with _send(conn, query, tokens, values) as cursor:
        result.start(cursor)
        rows = cursor.fetchmany(2)
        if len(rows) > 1:
            raise _late_error(
                cursor,
                f"fetch_one expects one row at most, but the query matched more than one row ({cursor.rowcount}). "
                "Use fetch_all, or make the query more exact",
            )
        return result.make(rows[0], may_be_none=True) if rows else None


@overload
def fetch_all(conn: psycopg.Connection[Any], query: str, /, *, returns: type[T], **values: Any) -> list[T]: ...
@overload
def fetch_all(conn: psycopg.Connection[Any], query: str, /, **values: Any) -> list[dict[str, Any]]: ...
def fetch_all(conn: psycopg.Connection[Any], query: str, /, *, returns: Any = None, **values: Any) -> Any:
    """Return every row as a dict, or as ``returns``: a dataclass, or a single type such as ``int``."""
    tokens = _check_call(conn, query, values)
    result = _Result(returns)
    with _send(conn, query, tokens, values) as cursor:
        result.start(cursor)
        return [result.make(row) for row in cursor]


def execute(conn: psycopg.Connection[Any], query: str, /, **values: Any) -> int:
    """Run a statement and return the number of rows changed, or 0 if PostgreSQL gives no number."""
    tokens = _check_call(conn, query, values)
    with _send(conn, query, tokens, values) as cursor:
        return max(cursor.rowcount, 0)


class _Result:
    """Turns rows into what ``returns`` asks for. A wrong ``returns`` raises before the query is sent."""

    def __init__(self, returns: Any) -> None:
        self.returns = returns
        self.is_dataclass = isinstance(returns, type) and dataclasses.is_dataclass(returns)
        self.is_single = isinstance(returns, type) and returns in _SINGLE_TYPES
        if returns is not None and not self.is_dataclass and not self.is_single:
            raise TypeError(f"returns must be a dataclass or a single type such as int or str, not {returns!r}")
        self.names: list[str] = []
        self.no_none = _fields_without_none(returns) if self.is_dataclass else set()

    def start(self, cursor: psycopg.Cursor[TupleRow]) -> None:
        self.cursor = cursor
        self.names = _column_names(cursor)
        if self.is_single and len(self.names) != 1:
            raise _late_error(cursor, f"returns={self.returns.__name__} needs one column, but the query gives {len(self.names)}")
        if self.is_dataclass:
            parameters = inspect.signature(self.returns).parameters.values()
            if not any(p.kind is p.VAR_KEYWORD for p in parameters):
                accepted = [p.name for p in parameters]
                required = [p.name for p in parameters if p.default is p.empty and p.kind is not p.VAR_POSITIONAL]
                problem = sqltext.columns_mismatch(self.returns.__name__, self.names, accepted, required)
                if problem:
                    raise _late_error(cursor, problem)

    def make(self, row: TupleRow, may_be_none: bool = False) -> Any:
        if self.is_single:
            if row[0] is None and not may_be_none:
                raise _late_error(self.cursor, f"a value is empty (None), but returns={self.returns.__name__} does not allow None")
            return row[0]
        values = dict(zip(self.names, row))
        if not self.is_dataclass:
            return values
        for name in self.names:
            if values[name] is None and name in self.no_none:
                place = f"{self.returns.__name__}.{name}"
                raise _late_error(self.cursor, f'column "{name}" is empty (None), but {place} does not allow None')
        return self.returns(**values)


def _fields_without_none(returns: Any) -> set[str]:
    """The fields that surely do not allow ``None``. A type hint that cannot be read is left out."""
    found = set()
    for field in dataclasses.fields(returns):
        # Look names up in the file of the class that defines the field, which may be a base class.
        owner = [c for c in returns.__mro__ if getattr(c, "__dataclass_fields__", {}).get(field.name) is field][-1]
        try:
            names = vars(sys.modules[owner.__module__])
            hint = typing.get_type_hints(cast(Any, SimpleNamespace(__annotations__={"x": field.type})), names)["x"]
            if _allows_none(hint) is False:
                found.add(field.name)
        except Exception:  # such as `str | None` on Python 3.9
            continue
    return found


def _allows_none(hint: Any) -> Optional[bool]:
    """``None`` if it is not clear."""
    if hint is Any or hint is type(None):
        return True
    outer = typing.get_origin(hint)
    if outer is typing.Union or type(hint).__name__ in ("UnionType", "Union"):
        answers = [_allows_none(part) for part in typing.get_args(hint)]
        return True if True in answers else None if None in answers else False
    if outer is typing.Literal:
        return None in typing.get_args(hint)
    kind = outer or hint
    return isinstance(None, kind) if isinstance(kind, type) else None


def _check_call(conn: psycopg.Connection[Any], query: str, values: dict[str, Any]) -> list[sqltext.Token]:
    """Find mistakes in the call before anything is sent."""
    if not isinstance(conn, psycopg.Connection):
        raise TypeError(f"this needs a psycopg 3 connection that is not async, not {type(conn).__name__}")
    tokens = sqltext.tokenize(query)
    mistake = sqltext.mistake_in_helper_call(tokens, values)
    if mistake is not None:
        raise ValueError(mistake[1])
    return tokens


def _send(
    conn: psycopg.Connection[Any], query: str, tokens: list[sqltext.Token], values: dict[str, Any]
) -> psycopg.Cursor[TupleRow]:
    # A plain cursor, whatever cursor or rows the connection is set up to use.
    cursor = psycopg.Cursor(conn, row_factory=tuple_row)
    try:
        return cursor.execute(cast(Any, sqltext.for_psycopg(query, tokens)), values or None)
    except BaseException:
        cursor.close()
        raise


def _column_names(cursor: psycopg.Cursor[TupleRow]) -> list[str]:
    if cursor.description is None:
        raise _late_error(cursor, "this statement returns no rows. Add RETURNING, or use execute")
    names = [column.name for column in cursor.description]
    repeated = sqltext.first_repeated(names)
    if repeated is not None:
        raise _late_error(cursor, sqltext.SAME_NAME.format(repeated))
    return names


def _late_error(cursor: psycopg.Cursor[TupleRow], problem: str) -> ResultError:
    if cursor.connection.info.transaction_status == TransactionStatus.IDLE:
        state = "any changes it made are saved, because the connection is in autocommit mode"
    else:
        state = (
            "any changes it made are not saved yet. Undo them with conn.rollback(), "
            "or let this error leave the conn.transaction() block"
        )
    return ResultError(f"{problem}. The statement has already run: {state}.")
