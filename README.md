# sqlvouch

**sqlvouch checks your SQL before your code runs.** PostgreSQL first, more databases planned.

**Status: in development, not released.** `sqlvouch check` works in this repository. The helpers and `returns=` are not built yet.

## Check your code
Set the address of a development or test database, then run the check in your project folder:

```
$env:DATABASE_URL = "postgresql://user@localhost/app"     # PowerShell
export DATABASE_URL="postgresql://user@localhost/app"     # macOS, Linux
sqlvouch check
```

It reads the SQL in your Python files (psycopg 3 and asyncpg) and asks PostgreSQL to prepare each query. It never runs them. Add `--format json` for machine-readable results, or `# sqlvouch: ignore` to silence a line. To skip more folders, add this to `pyproject.toml`:

```
[tool.sqlvouch]
exclude = ["old", "scripts/tmp"]
```

## What a passing check will not prove
- **That your app has permission to run the query.** PostgreSQL checks table permissions when a query runs, not when it is prepared, and sqlvouch never runs your query.
- **That the query is safe or does what you meant.** A `DELETE` with a wrong but valid `WHERE` passes.

## Working on sqlvouch
You need Python 3.14, PostgreSQL 16 on this computer, and the nine practice databases (see `testbeds/README.md`). From the project folder, with the virtual environment active:

```
python -m pip install -e . --group dev
python -m pytest
python -m mypy
```

The tests log in as `postgres`, using the `PGPASSWORD` environment variable. They:
- create the database `sqlvouch_test` and rebuild its two tables on every run;
- create the user `sqlvouch_limited`, with a new random password on every run and no password in between;
- give that user read access to the nine practice databases, and change nothing else in them.

Most tests are marked as expected failures (`xfailed`) until the feature they describe is built.
