"""Check one query against a database, without ever running it."""

from __future__ import annotations

from sqlvouch.results import QueryResult


def check_sql(query_text: str, database_url: str) -> QueryResult:
    """Check one query against the database at ``database_url``."""
    raise NotImplementedError("check_sql is built in step 2")
