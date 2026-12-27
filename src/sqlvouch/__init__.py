"""sqlvouch checks your SQL before your code runs."""

from sqlvouch.checker import check_sql
from sqlvouch.helpers import execute, fetch_all, fetch_one
from sqlvouch.results import Finding, QueryResult, SetupError

__version__ = "0.1.0.dev0"

__all__ = ["Finding", "QueryResult", "SetupError", "check_sql", "execute", "fetch_all", "fetch_one"]
