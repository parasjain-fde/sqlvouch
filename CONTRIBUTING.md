# Contributing

sqlvouch is a young project, written by one person. Reports of wrong results are the most useful help.

## Report a problem

Open an [issue](https://github.com/parasjain-fde/sqlvouch/issues) with:

- the query, and the Python line that uses it;
- the `CREATE TABLE` statements of its tables;
- what sqlvouch printed, and what you expected;
- your versions of Python, PostgreSQL and psycopg.

Please make up the names and data. Never post passwords or real data.

**An error for a query that works is a bug,** unless [RESULTS.md](RESULTS.md#known-limits) lists it as a known limit. When sqlvouch cannot be sure, it should say so.

## Set up

You need Python 3.14, and PostgreSQL 16 or 18 running on your own computer. In the project folder:

```
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e . --group dev
```

The tests log in as `postgres`. Put its password in `PGPASSWORD`, as shown in [Passwords](docs/passwords.md).

Then load the nine small practice databases. **This deletes and rebuilds the databases whose names start with `sv_`:**

```
python testbeds/generate.py --size small
```

## Run the tests

```
python -m pytest
python -m mypy
```

On your PostgreSQL server, the tests:

- create the database `sqlvouch_test` and rebuild its two tables on every run;
- create the user `sqlvouch_limited`, with a new random password on every run and no password in between;
- give that user read access to the practice databases, and change nothing else in them.

`python benchmark/run.py` measures the results again and rewrites `RESULTS.md`.

## Before you change code

- Describe larger changes in an issue first.
- sqlvouch must never run a user's query, and never import or run a user's code.
- Add a test that fails without your change.
- The code must work on Python 3.9.
- The examples in the README and in `docs/` are run by the tests. Keep them real.
