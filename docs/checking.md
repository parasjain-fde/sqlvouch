# Checking your code

`sqlvouch check` reads the Python files in the current folder and its subfolders. It checks the SQL it finds against the database in `DATABASE_URL`.

Use a development or test database that has the same tables as your app. sqlvouch only asks PostgreSQL to prepare your queries. It never runs them.

## A longer example

The file `app.py`:

```python
from dataclasses import dataclass

from sqlvouch import fetch_all, fetch_one


@dataclass
class User:
    id: int
    name: str
    email: str


def examples(conn, order_id: int, name: str, table: str):
    conn.execute("SELECT id FROM ordres")
    conn.execute("SELECT id FROM orders WHERE id = %s AND user_id = %s", (order_id,))
    conn.execute("SELECT id FORM orders")
    conn.execute("DELETE FROM orders")
    conn.execute("SELECT id, total FROM orders WHERE id = %s", (order_id,))
    conn.execute(f"SELECT id FROM {table}")
    conn.execute("SELECT id FROM ordres")  # sqlvouch: ignore
    fetch_one(conn, "SELECT id FROM users WHERE id = :user_id", user_id=name)
    fetch_all(conn, "SELECT id, name, email FROM users", returns=User)
```

What sqlvouch prints:

```text
app.py:14  table "ordres" does not exist. Did you mean "orders"?
app.py:15  the query needs 2 values, but 1 is passed
app.py:16  syntax error at or near "orders"
app.py:17  warning: DELETE has no WHERE, so it deletes every row
app.py:19  unchecked: the query is built while the program runs, so it cannot be read here
app.py:20  ignored by comment
app.py:21  :user_id is str, but the query needs integer
app.py:22  column "email" can be empty, but User.email does not allow None

Checked against PostgreSQL 16.16, database "app". No query was run.
Result: 2 passed, 0 partly checked, 5 failed, 1 unchecked, 1 ignored, 1 warning.
Skipped and not listed: 0 execute/fetch calls that do not look like SQL.
```

## What the words mean

| Word | Meaning |
|---|---|
| passed | No problem found |
| partly checked | The query was checked, but something about it is not certain. The report says what |
| failed | There is an error to fix |
| unchecked | sqlvouch could not check it. The report says why |
| ignored | You silenced it with a comment |

A `warning` points out something risky that may be intended. A query with only a warning counts as passed.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | No errors. There may be warnings, or queries that were not checked |
| 1 | At least one query failed |
| 2 | The check could not start, for example because the database cannot be reached |

## Which calls are read

- `execute`, `executemany`, `fetch`, `fetchrow` and `fetchval`, with values written as `%s`, `%(name)s` (psycopg 3) or `$1` (asyncpg), and the three [helpers](helpers.md).
- A query kept in a variable is found if the variable is set once, to plain text, in the same function or file.
- With asyncpg, the types of your values are not checked.
- For other database drivers, such as psycopg2 and sqlite3, queries are listed as "unchecked".
- Statements such as `ALTER` and `CREATE` are listed as "unchecked", because PostgreSQL does not check them without running them.

## When it is not sure

Two common cases:

- **Text sent to a date, uuid or similar column.** Only running the query shows whether the text fits.
- **`psycopg.ClientCursor` or `register_loader` anywhere in the project.** They change how values are sent or read, so some type errors become "not sure".

All known limits are in [RESULTS.md](../RESULTS.md#known-limits).

## Settings

To silence one query, put `# sqlvouch: ignore` on any line of the call. The report still lists it.

Hidden folders, virtual environments, `build`, `dist` and `site-packages` are skipped. To skip more folders, add this to `pyproject.toml`:

```toml
[tool.sqlvouch]
exclude = ["old", "scripts/tmp"]
```

## JSON

`sqlvouch check --format json` prints the same report for other programs. For the [example in the README](../README.md#the-problem):

```json
{
  "database": "PostgreSQL 16.16, database \"app\"",
  "results": [
    {
      "file": "orders.py",
      "line": 6,
      "status": "fail",
      "findings": [
        {
          "code": "unknown-column",
          "level": "error",
          "message": "column \"totl\" does not exist. Did you mean \"total\"?"
        }
      ]
    }
  ],
  "summary": {
    "pass": 0,
    "partial": 0,
    "fail": 1,
    "unchecked": 0,
    "ignored": 0,
    "warnings": 0
  },
  "skipped_folders": [],
  "skipped_calls": 0
}
```

## From Python

`check_sql` checks a single query. Give it the query and the address of your database:

```pycon
>>> from sqlvouch import check_sql
>>> result = check_sql("SELECT totl FROM orders", database_url)
>>> result.status
'fail'
>>> result.findings[0].message
'column "totl" does not exist. Did you mean "total"?'

```
