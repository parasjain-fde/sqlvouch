"""Small helpers that run a query on the developer's own psycopg 3 connection.

``conn`` and ``sql`` are positional-only, so a query may use ``:conn`` and ``:sql``
as value names. ``returns`` is the only reserved name.
"""

from __future__ import annotations

from typing import Any, Optional, TypeVar, overload

import psycopg

T = TypeVar("T")


@overload
def fetch_one(conn: psycopg.Connection[Any], sql: str, /, *, returns: type[T], **values: Any) -> Optional[T]: ...
@overload
def fetch_one(conn: psycopg.Connection[Any], sql: str, /, **values: Any) -> Optional[dict[str, Any]]: ...
def fetch_one(conn: psycopg.Connection[Any], sql: str, /, **values: Any) -> Any:
    """Return the first row, or ``None`` if there is none."""
    raise NotImplementedError("fetch_one is built in step 3")


@overload
def fetch_all(conn: psycopg.Connection[Any], sql: str, /, *, returns: type[T], **values: Any) -> list[T]: ...
@overload
def fetch_all(conn: psycopg.Connection[Any], sql: str, /, **values: Any) -> list[dict[str, Any]]: ...
def fetch_all(conn: psycopg.Connection[Any], sql: str, /, **values: Any) -> Any:
    """Return every row."""
    raise NotImplementedError("fetch_all is built in step 3")


def execute(conn: psycopg.Connection[Any], sql: str, /, **values: Any) -> int:
    """Run a statement and return the number of rows changed."""
    raise NotImplementedError("execute is built in step 3")
