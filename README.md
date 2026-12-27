# sqlvouch

**sqlvouch checks your SQL before your code runs.** PostgreSQL first, more databases planned.

**Status: getting ready for the first release, 0.1.** It is not on PyPI yet, so the install command below does not work until then.

## Install
```
pip install sqlvouch
```
You need Python 3.9 or newer, and a PostgreSQL development or test database with your tables in it. sqlvouch is tested on PostgreSQL 16 and 18.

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

### If your database needs a password
**Never write the password into a file of your project,** and leave it out of `DATABASE_URL`. Such files often end up in Git, where others can read them. Use one of these instead:

**1. `PGPASSWORD`, for one terminal window.** These commands ask for the password, so it is not kept in your command history:
```
$env:PGPASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Password" -AsSecureString)).Password     # PowerShell
read -rs PGPASSWORD; export PGPASSWORD     # macOS, Linux: type it and press Enter, nothing is shown
```

**2. A password file in your own user folder,** so you do not have to type it each time. It has one line for each database:
```
localhost:5432:app:user:your-password
```
- Windows: `%APPDATA%\postgresql\pgpass.conf`
- macOS, Linux: `~/.pgpass`. Run `chmod 600 ~/.pgpass`, or PostgreSQL ignores the file.
- Write the host the same way as in `DATABASE_URL`: `localhost` and `127.0.0.1` do not match each other.

On a build server, keep the password in its secret store and pass it as `PGPASSWORD`.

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
- **That your data fits.** Broken table rules, duplicate rows and numbers that are too large only show when the query runs.

**When it is not sure, it says so.** Two examples:
- Text sent to a date, uuid or similar column: only running the query shows whether it fits.
- Your project uses `psycopg.ClientCursor` or `register_loader`, in any file: these change how values are sent or read, so some type errors become "not sure".

## Test results
We broke correct queries on made-up databases mechanically, for example with a misspelled name or a value of the wrong type, really ran every one, and compared:
- **3188 of 3252** queries that fail were caught, 40 were reported as "not sure" and **24 were missed**, all because the rows broke a rule of the table, such as a missing parent row.
- **53 of 560** queries that work got an error. In 40 of them a value declared `str` was sent where a number is needed, and the text happened to be a number. sqlvouch reports that on purpose. In the other 13, the declared result did not fit the column, but the rows happened to fit.
- We also wrote 40 difficult cases by hand. sqlvouch missed 15 of them, gave 3 false alarms, was "not sure" about 21 and rightly passed 1.

Most of the broken queries are simple mistakes, so this does not mean it finds 98% of all bugs. [RESULTS.md](https://github.com/parasjain-fde/sqlvouch/blob/main/RESULTS.md) lists every miss, every false alarm and the known limits.

## Working on sqlvouch
This part is for the source repository. You need Python 3.14, PostgreSQL 16 on this computer, and the nine practice databases (see `testbeds/README.md`). From the project folder, with the virtual environment active:

```
python -m pip install -e . --group dev
python -m pytest
python -m mypy
python benchmark/run.py     # measures again and rewrites RESULTS.md
```

The tests log in as `postgres`, using the `PGPASSWORD` environment variable. They:
- create the database `sqlvouch_test` and rebuild its two tables on every run;
- create the user `sqlvouch_limited`, with a new random password on every run and no password in between;
- give that user read access to the nine practice databases, and change nothing else in them.

