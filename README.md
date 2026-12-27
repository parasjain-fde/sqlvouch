# sqlvouch

**sqlvouch checks the SQL in your Python code before the code runs.**

[![CI](https://github.com/parasjain-fde/sqlvouch/actions/workflows/ci.yml/badge.svg)](https://github.com/parasjain-fde/sqlvouch/actions/workflows/ci.yml)
[![Python 3.9 to 3.14](https://img.shields.io/badge/python-3.9%20to%203.14-3776ab)](https://github.com/parasjain-fde/sqlvouch/blob/main/pyproject.toml)
[![Tested on PostgreSQL 16 and 18](https://img.shields.io/badge/PostgreSQL-16%20and%2018-4169e1)](https://github.com/parasjain-fde/sqlvouch/blob/main/.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-2ea44f)](https://github.com/parasjain-fde/sqlvouch/blob/main/LICENSE)

> **Status:** version 0.1 is being prepared. It is not on PyPI yet, so `pip install sqlvouch` does not work until then.

## The problem

To Python, a query is just text. A misspelled column or a missing value stays hidden until that line runs, which may be in front of a user.

This function looks fine, but the column is called `total`, not `totl`:

```python
import psycopg


def large_orders(conn: psycopg.Connection, minimum: int):
    return conn.execute(
        "SELECT id, totl FROM orders WHERE total > %s", (minimum,)
    ).fetchall()
```

`sqlvouch check` finds it without running your code or your query:

```text
orders.py:6  column "totl" does not exist. Did you mean "total"?

Checked against PostgreSQL 16.16, database "app". No query was run.
Result: 0 passed, 0 partly checked, 1 failed, 0 unchecked, 0 ignored, 0 warnings.
Skipped and not listed: 0 execute/fetch calls that do not look like SQL.
```

## How it works

![sqlvouch reads your Python files, PostgreSQL prepares each query without running it, and you get a report](https://raw.githubusercontent.com/parasjain-fde/sqlvouch/main/docs/workflow.png)

1. sqlvouch reads your `.py` files and finds the SQL in psycopg 3 and asyncpg calls. It never imports or runs your code.
2. It asks your development database to **prepare** each query. PostgreSQL then checks the query against your real tables, but does not run it.
3. You get one report with the problems it found, each with its file and line. Queries it found but could not check are listed too.

## Quick start

You need Python 3.9 or newer, and a PostgreSQL development or test database that contains your tables.

**1. Install it** (once it is on PyPI):

```
pip install sqlvouch
```

**2. Say which database to check against.**

```
# macOS, Linux
export DATABASE_URL="postgresql://user@localhost/app"

# Windows PowerShell
$env:DATABASE_URL = "postgresql://user@localhost/app"
```

Does your database need a password? Keep it out of this address: see [Passwords](https://github.com/parasjain-fde/sqlvouch/blob/main/docs/passwords.md).

**3. Run the check** in your project folder:

```
sqlvouch check
```

The exit code is 1 if a query has an error, so it can also stop a build.

## What it finds

| Mistake | What sqlvouch prints |
|---|---|
| Misspelled table | `table "ordres" does not exist. Did you mean "orders"?` |
| Wrong number of values | `the query needs 2 values, but 1 is passed` |
| Broken SQL | `syntax error at or near "orders"` |
| Wrong type of value | `:user_id is str, but the query needs integer` |
| `DELETE` or `UPDATE` without `WHERE` | `warning: DELETE has no WHERE, so it deletes every row` |
| Result that does not fit your dataclass (only for `fetch_one` or `fetch_all` with `returns=`) | `column "email" can be empty, but User.email does not allow None` |

The code behind each message is in [Checking your code](https://github.com/parasjain-fde/sqlvouch/blob/main/docs/checking.md).

## Optional helpers

The check works on the code you already have. If you like, sqlvouch also has three small functions for psycopg 3, with named values and typed results:

```python
from sqlvouch import fetch_one


def get_user(conn, user_id: int):
    return fetch_one(conn, "SELECT id, name FROM users WHERE id = :user_id", user_id=user_id)
```

See [Helpers](https://github.com/parasjain-fde/sqlvouch/blob/main/docs/helpers.md).

## What a passing check does not prove

- **That the query does what you meant.** A `DELETE` with a wrong but valid `WHERE` passes.
- **That your data fits.** Duplicate rows or a missing parent row only show when the query runs.
- **That your app has permission.** PostgreSQL checks table permissions only when a query runs.

## Test results

Correct queries on made-up databases were broken in many ways, for example with a misspelled name. Every one was then really run, and the outcome compared with what sqlvouch said:

| Outcome | Queries |
|---|---|
| Failing queries that were caught | 3188 of 3252 |
| Failing queries reported as "not sure" | 40 |
| Failing queries that were missed | 24 |
| Working queries wrongly reported as errors | 53 of 560 |

**This does not mean it finds 98% of all bugs.** Most of these are simple mistakes.

Another 40 cases were written by hand. They were chosen because they are difficult, so they are not a fair sample of normal code. Of these, sqlvouch caught 0, missed 15, gave 3 false alarms, was "not sure" about 21 and rightly passed 1.

[RESULTS.md](https://github.com/parasjain-fde/sqlvouch/blob/main/RESULTS.md) lists every miss, every false alarm and the [known limits](https://github.com/parasjain-fde/sqlvouch/blob/main/RESULTS.md#known-limits).

## Documentation

- [Checking your code](https://github.com/parasjain-fde/sqlvouch/blob/main/docs/checking.md): the report, settings, JSON and exit codes
- [Passwords](https://github.com/parasjain-fde/sqlvouch/blob/main/docs/passwords.md): how to connect safely
- [Helpers](https://github.com/parasjain-fde/sqlvouch/blob/main/docs/helpers.md): `fetch_one`, `fetch_all`, `execute` and typed results
- [Contributing](https://github.com/parasjain-fde/sqlvouch/blob/main/CONTRIBUTING.md) and [Changelog](https://github.com/parasjain-fde/sqlvouch/blob/main/CHANGELOG.md)

## License

[MIT](https://github.com/parasjain-fde/sqlvouch/blob/main/LICENSE)
