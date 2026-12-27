# Helpers

Three optional functions for psycopg 3. `sqlvouch check` also works without them.

| Function | Returns |
|---|---|
| `fetch_one` | The only row as a dict, or `None` if there is none |
| `fetch_all` | Every row, as a list of dicts |
| `execute` | The number of rows changed |

```pycon
>>> from sqlvouch import execute, fetch_all, fetch_one
>>> fetch_one(conn, "SELECT id, name FROM users WHERE id = :user_id", user_id=1)
{'id': 1, 'name': 'Asha'}
>>> fetch_all(conn, "SELECT id, name FROM users WHERE id = ANY(:ids) ORDER BY id", ids=[1, 3])
[{'id': 1, 'name': 'Asha'}, {'id': 3, 'name': 'Meera'}]
>>> execute(conn, "UPDATE users SET name = :name WHERE id = :user_id", name="Ravi K", user_id=2)
1

```

- `conn` is your own psycopg 3 connection (not async). The helpers never open, commit or close it.
- Write values as `:name`. They are sent separately, never pasted into the SQL.
- A missing or extra value raises an error before anything is sent.
- A plain `%` needs no doubling. `:returns` is the only name you cannot use.

## Typed results

Add `returns=` to get a dataclass, or a single value:

```pycon
>>> from dataclasses import dataclass
>>> from typing import Optional
>>> @dataclass
... class User:
...     id: int
...     name: str
...     email: Optional[str]
...
>>> fetch_one(conn, "SELECT id, name, email FROM users WHERE id = :user_id", returns=User, user_id=1)
User(id=1, name='Asha', email='asha@example.com')
>>> fetch_one(conn, "SELECT count(*) FROM users", returns=int)
3

```

`sqlvouch check` compares the column names, their types, and whether a column can be empty. It says "partly checked" when it is not sure, for example for a view or a calculation.

- Columns are matched by name. A field with a default may be missing from the query.
- `numeric` columns arrive as `Decimal`, not `float`.
- When your code runs, a `None` for a field that does not allow it raises `ResultError`. Other type mistakes are only found by `sqlvouch check`.
- On Python 3.9, write `Optional[str]`. A field written as `str | None` cannot be read there, so it is not checked when your code runs.
- With a single type, `None` can mean two things: `returns=str` gives `None` when there is no row, and also when the value is empty. Use a dataclass to tell them apart.

## Errors after the statement has run

Some mistakes only show in the result. An `UPDATE ... RETURNING` has already changed rows when `ResultError` is raised for one of these:

- `fetch_one` matches more than one row;
- two result columns have the same name;
- `fetch_one` or `fetch_all` is used on a statement that returns no rows;
- the result does not fit `returns=`.

The changes are not saved until you commit, so `conn.rollback()` undoes them. In autocommit mode they are saved at once. The error message says which one applies.

`sqlvouch check` finds most of these before your code runs, but not `fetch_one` matching several rows, which depends on your data.
