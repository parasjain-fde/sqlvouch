# Changelog

## 0.1.0 (not released yet)

The first version.

- `sqlvouch check` finds the SQL in Python files that use psycopg 3 or asyncpg, and checks it against a PostgreSQL database without running it.
- It reports syntax errors, unknown tables and columns, wrong numbers, names and types of values, and `UPDATE` or `DELETE` without `WHERE`.
- It lists the queries it found but could not check, and why.
- Text and JSON reports, an `exclude` setting, and `# sqlvouch: ignore`.
- `check_sql` checks a single query from Python.
- Optional helpers for psycopg 3: `fetch_one`, `fetch_all` and `execute`, with named values.
- `returns=` gives a dataclass or a single value, and the check compares it with the columns of the query.
- Tested on Python 3.9 to 3.14 with PostgreSQL 16, and on Python 3.14 with PostgreSQL 18.
