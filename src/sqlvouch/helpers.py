"""Small helpers that run a query on the developer's own psycopg 3 connection.

They never open, commit or close the connection. ``conn`` and ``query`` are positional-only,
so values may be called ``:conn`` and ``:query``. ``returns`` is the only reserved name.

Some mistakes can only be seen in the result: two columns with the same name, no rows to read,
or more than one row in ``fetch_one``. **The statement has already run by then.** ``ResultError``
says whether its changes are saved or can still be undone with ``conn.rollback()``.
"""

from __future__ import annotations

from typing import Any, Optional, TypeVar, cast, overload

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import TupleRow, tuple_row

from sqlvouch import sqltext

T = TypeVar("T")


class ResultError(Exception):
    """The statement has already run, but its result cannot be returned safely."""


@overload
def fetch_one(conn: psycopg.Connection[Any], query: str, /, *, returns: type[T], **values: Any) -> Optional[T]: ...
@overload
def fetch_one(conn: psycopg.Connection[Any], query: str, /, **values: Any) -> Optional[dict[str, Any]]: ...
def fetch_one(conn: psycopg.Connection[Any], query: str, /, *, returns: Any = None, **values: Any) -> Any:
    """Return the only row as a dict, or ``None`` if there is none.

    Raises ``ResultError`` if there is more than one row. The statement has already run by then.
    """
    with _run(conn, query, values, returns) as cursor:
        names = _column_names(cursor)
        rows = cursor.fetchmany(2)
        if len(rows) > 1:
            raise _late_error(
                cursor,
                f"fetch_one expects one row at most, but the query matched more than one row ({cursor.rowcount}). "
                "Use fetch_all, or make the query more exact",
            )
        return dict(zip(names, rows[0])) if rows else None


@overload
def fetch_all(conn: psycopg.Connection[Any], query: str, /, *, returns: type[T], **values: Any) -> list[T]: ...
@overload
def fetch_all(conn: psycopg.Connection[Any], query: str, /, **values: Any) -> list[dict[str, Any]]: ...
def fetch_all(conn: psycopg.Connection[Any], query: str, /, *, returns: Any = None, **values: Any) -> Any:
    """Return every row as a dict."""
    with _run(conn, query, values, returns) as cursor:
        names = _column_names(cursor)
        return [dict(zip(names, row)) for row in cursor]


def execute(conn: psycopg.Connection[Any], query: str, /, **values: Any) -> int:
    """Run a statement and return the number of rows changed, or 0 if PostgreSQL gives no number."""
    with _run(conn, query, values) as cursor:
        return max(cursor.rowcount, 0)


def _run(
    conn: psycopg.Connection[Any], query: str, values: dict[str, Any], returns: Any = None
) -> psycopg.Cursor[TupleRow]:
    if not isinstance(conn, psycopg.Connection):
        raise TypeError(f"this needs a psycopg 3 connection that is not async, not {type(conn).__name__}")
    tokens = sqltext.tokenize(query)
    mistake = sqltext.mistake_in_helper_call(tokens, values)
    if mistake is not None:
        raise ValueError(mistake[1])
    if returns is not None:
        raise NotImplementedError("returns= is built in step 4")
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
