# sqlvouch

**sqlvouch checks your SQL before your code runs.** PostgreSQL first, more databases planned.

**Status: in development, not released.** `sqlvouch check`, the three helpers and `returns=` work in this repository.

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

## The helpers (optional)
```python
from sqlvouch import execute, fetch_all, fetch_one

def get_user(conn, user_id: int):
    return fetch_one(conn, "SELECT id, name FROM users WHERE id = :user_id", user_id=user_id)
```
- `conn` is your own psycopg 3 connection (not async). The helpers never open, commit or close it.
- `fetch_one` returns a dict or `None`, `fetch_all` a list of dicts, `execute` the number of rows changed.
- Write values as `:name`. A plain `%` needs no doubling. `:returns` is the only name you cannot use.
- `sqlvouch check` also compares the types of your values with the database, when it can see them: `user_id: int` above.

**Some errors come after the statement has run.** These mistakes only show in the result, so an `UPDATE ... RETURNING` has already changed rows when `ResultError` is raised:
- `fetch_one` matches more than one row;
- two result columns have the same name;
- `fetch_one` or `fetch_all` is used on a statement that returns no rows;
- the result does not fit `returns=` (see below).

The changes are not saved until you commit, so `conn.rollback()` undoes them. In autocommit mode they are saved at once. The error message says which one applies. `sqlvouch check` finds most of these before your code runs, but not `fetch_one` matching several rows, which depends on your data.

## Check what comes back (optional)
```python
@dataclass
class User:
    id: int
    name: str
    email: Optional[str]

user = fetch_one(conn, "SELECT id, name, email FROM users WHERE id = :id", returns=User, id=5)
total = fetch_one(conn, "SELECT count(*) FROM users", returns=int)
```
- `sqlvouch check` compares the column names, their types, and whether a column can be empty. It says "partly checked" when it is not sure, for example for a view, a calculation, or a dataclass with an unusual base class.
- Columns are matched by name. A field with a default may be missing from the query.
- `numeric` columns arrive as `Decimal`, not `float`.
- When your code runs, a `None` for a field that does not allow it raises `ResultError`. Other type mistakes are only found by `sqlvouch check`. On Python 3.9, write `Optional[str]`: a field written as `str | None` cannot be read there, so it is not checked.
- **`None` can mean two things** with a single type: `fetch_one(conn, "SELECT email ...", returns=str)` gives `None` when there is no such user, and also when the user has no email. Use a dataclass to tell them apart.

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

