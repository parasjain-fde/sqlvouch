# sqlvouch

**sqlvouch checks your SQL before your code runs.** PostgreSQL first, more databases planned.

**Status: in development. Nothing works yet, and nothing is released.** The package layout and the tests exist; the checker comes next.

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
