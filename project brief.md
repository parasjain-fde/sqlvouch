# sqlvouch: project brief

**sqlvouch checks your SQL before your code runs.** PostgreSQL first, more databases planned.

**Status:** version 0.1.0 was released on 27 Dec 2026, and every step in section 11 is done. The later versions in section 14 are not started.

## 1. The goal
A developer should get value in five minutes without learning anything new. Everything beyond that is optional and added one small step at a time.

sqlvouch is not an ORM or a query builder.

## 2. Three levels of use

### Level 1: check the code you already have (no changes)
```
pip install sqlvouch
export DATABASE_URL=postgresql://localhost/app
sqlvouch check
```
It scans the current folder for SQL strings passed to `execute`, `executemany`, `fetch`, `fetchrow` and `fetchval` (psycopg `%s` and `%(name)s`, asyncpg `$1`).

It reports SQL syntax errors, unknown tables and columns, and a wrong number or wrong names of values where they are visible in the call.

```
src/orders.py:31  column "totl" does not exist. Did you mean "total"?
```

### Level 2: one simple helper
```python
from sqlvouch import fetch_one

def get_user(conn, user_id: int):
    return fetch_one(conn, "SELECT id, name, email FROM users WHERE id = :user_id",
                     user_id=user_id)
```
- `fetch_one` returns a dict or `None`, `fetch_all` returns a list of dicts, `execute` returns the number of rows changed, or 0 if PostgreSQL gives no number (`CREATE TABLE`).
- These raise a clear error instead of losing data silently: two result columns with the same name (`u.id, o.id`), reading rows from a statement that returns none (`UPDATE` without `RETURNING`), and `fetch_one` matching more than one row. The statement has already run by then, so the message and the documentation say so, and say whether the changes are saved or can be rolled back.
- A missing or extra value name raises an error before anything is sent.
- `conn` and `query` are positional-only, so values may be called `:conn` and `:query`. `:returns` gives a clear error.
- `%` needs no doubling in a helper. Writing `%s`, `%(name)s` or `$1` in a helper gives an error that says to use `:name`.
- `conn` is the developer's own psycopg 3 connection. The helpers do not open, commit or close it.
- Values are sent as driver parameters, never pasted into the SQL.
- The checker also checks value **types** when it can see them: a literal, or a function argument with a type hint (`user_id: int` above). Otherwise it says "type unchecked".
  - It gives PostgreSQL the visible types when preparing, as psycopg does. psycopg picks the size of an `int` from its value, so an `int` hint is an error only if every size fails.
  - A type hint counts only if the argument is never changed in the function.
  - Known types: `int`, `float`, `str`, `bool`, `bytes`, `Decimal`, `date`, `datetime`, `time`, `timedelta`, `UUID`, lists of these, and `X | None`.
  - `str` is an error only for number columns. For dates, UUIDs, booleans, JSON and enums it is "type unchecked", because text such as `2026-01-01` works. The same goes for text that the query itself converts (`:a::int`).
  - Warn when a value may be `None` and the query would then fail, as in `(:a IS NULL OR id = :a)`. `:a::int IS NULL` works.
- Plain psycopg calls use the visible types too, but a type that is not visible does not make them "partial". asyncpg has its own type rules and is left out.
- For a list with `IN`, the message says to write `= ANY(:ids)`.

### Level 3: check what comes back (optional)
```python
@dataclass
class User:
    id: int
    name: str
    email: str | None

user = fetch_one(conn, "SELECT id, name, email FROM users WHERE id = :user_id",
                 returns=User, user_id=user_id)   # typed as User | None
```
The checker compares the columns, their types and whether they can be empty with `User`. mypy and Pyright see the result type. `returns` is therefore a reserved value name.
- Columns are matched by name, in any order. An extra column is an error. A missing one is an error unless the field has a default.
- `numeric` arrives as `Decimal`, so `float` is an error. JSON, enums and the contents of lists are "type unchecked".
- A dataclass in another file of the same project is read, but never imported or run. A dataclass that cannot be read completely (unusual base classes or decorators, `field(init=False)`, `InitVar`, `__post_init__`) is "partly checked": no pass and no error by guesswork.
- `fetch_one(..., returns=str)` gives `None` both for "no row" and for "an empty value". Its type is `str | None`, so this is not an error; the documentation says so.
- In the helper, a wrong `returns` (such as `dict`) raises before anything is sent. Wrong columns, or a `None` for a field (or a `fetch_all` list of single values) that does not allow it, raise `ResultError`, after the statement has run. If a type hint cannot be read at runtime (`str | None` on Python 3.9), that field is not checked. Other type mistakes are found only by `sqlvouch check`.
- A value with the type hint `dict` gives a warning that suggests `Jsonb(...)`, because psycopg cannot send a plain dict.

## 3. Version 0.1 scope
- Python 3.9 to 3.14 (3.15 once the tests pass on it). 3.9 and 3.10 are past end of life, but many projects still run them
  - No syntax or standard-library features newer than 3.9 (no `match`; `from __future__ import annotations` for `X | Y` hints)
  - Use `tomli` below 3.11, where `tomllib` does not exist
  - On 3.9, pip installs the older psycopg 3.2 series, so use nothing that only 3.3 has
  - CI runs the tests on every supported version
  - mypy checks for 3.10 and above, because its current versions cannot target 3.9. The test runs cover 3.9
- Installing sqlvouch also installs `psycopg[binary]`, so it works without a separate PostgreSQL client library. It cannot be installed on systems with no ready-made binary
- PostgreSQL 16 or later
- Helpers: psycopg 3, not async. The checker also reads asyncpg calls.
- `returns=`: a dataclass or a single scalar type
- Enums and other custom types are reported as "type unchecked", never as an error or a pass
- MIT license, fully type hinted

## 4. What the checker must do
1. Scan files with `ast`. Never import or run the user's code.
   - Skip virtual environments (also recognised by their `pyvenv.cfg` file), hidden folders, `build/`, `dist/` and `site-packages`. The report says which folders were skipped.
   - List a `.py` file that cannot be read or parsed as "unchecked", with the reason, and carry on. It does not make the check fail.
2. Skip strings that are not SQL, so unrelated `execute` methods do not cause false errors. If the first word closely resembles an SQL word (`SELCT`), report "unchecked". This applies only to strings passed to the database calls sqlvouch scans, not to every string in a file.
   - Follow a variable that is set once, to plain text, in the same function or file. If the query is imported (`from queries import GET_USER`), report "unchecked" and say it comes from another file.
   - If the query text is completely hidden (`pool.execute(job)`), list it as "unchecked" only when the file imports a database driver.
   - If the file imports no database driver, require the shape of SQL (`SELECT ... FROM`, `INSERT INTO`, `UPDATE ... SET`, `DELETE FROM`), so English such as `select tool` is not reported.
   - The report ends with a count of the `execute`/`fetch` calls that were skipped and not listed, so nothing disappears silently. The result line also counts warnings. If no SQL was found, it says so, and never "all passed".
3. Report SQL built at runtime as "unchecked", not as a failure. Do the same when a file imports another database driver (psycopg2, sqlite3, MySQL) and it is not clear which driver a call uses.
4. Prepare and describe each statement (psycopg `pgconn.prepare` and `describe_prepared`). **Never execute the user's query.** Use a separate, short read-only transaction for each query and roll it back, so one bad query cannot affect the next. If PostgreSQL cannot work out the type of a value, report "unchecked" unless the value types are visible in the code.
   - The same goes for other type errors in a query that has values, because some correct queries fail when they are only prepared. `UPDATE users SET id = CASE WHEN id = 1 THEN %s ELSE %s END` runs in psycopg with numbers, but PostgreSQL first takes the values for text. This covers SQLSTATE 42P18, 42P08, 42725, 42804 and 42883. A function name that does not exist is still an error, and so is a type error in a query without values.
   - Text sent to a date, uuid, enum or similar column is "partly checked", with the helpers and with plain psycopg.
   - Some settings change how psycopg sends or reads values, and sqlvouch cannot see which connection gets them. So they count for the whole project, whichever file they are in. `ClientCursor`: type errors in plain psycopg calls become "unchecked" (the helpers always use a normal cursor). `register_loader`: result columns of that type are "partly checked".
   - Wait at most 5 seconds for a locked table, then report "unchecked".
   - If the values passed are not visible (`execute(query, params)`), check the SQL and report "partial".
   - A missing table is "unchecked", not an error, when the project's own code creates it, or when it exists in another schema. Name that schema in the message.
5. Work out whether a result column can be empty, including after outer joins (the catalogue plus the text of the query). Never use `EXPLAIN`: planning can run the user's own functions, and it needs table permissions. Fail only when sure that an empty value can come back, and pass only when sure that none can; otherwise say "partly checked".
   - Sure it can: a nullable column, or a table joined with `LEFT JOIN`, in a plain `SELECT` where no `WHERE`, `HAVING` or inner join mentions that column (or, for `LEFT JOIN`, that table), and no foreign key, `CHECK`, trigger, row security or child table could rule it out.
   - Sure it cannot: a `NOT NULL` column that no outer join, `ROLLUP`, `CUBE` or `GROUPING SETS` can empty, and `count(...)`.
   - Partly checked: everything else, such as views, calculations, and `RIGHT` and `FULL` joins.
6. Turn `:name` into the driver's style, ignoring colons in strings, comments, quoted identifiers, dollar-quoted blocks and `::` casts.
7. Report all errors in one run, with file and line, in plain English. In a query that covers several lines, give the line of the wrong word.
8. Exit 0 when there are no errors (warnings and "unchecked" also exit 0), 1 on query errors, 2 on setup errors. A missing database address must say exactly what to type.

9. Data-changing statements (`INSERT`, `UPDATE`, `DELETE`, `MERGE`) are checked by preparing them only, like reads. Never run them, not even inside a rolled-back transaction.
10. Only statements that read or change rows are checked (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `WITH`, `VALUES`, `TABLE`). All others, such as `ALTER`, `DROP`, `CREATE`, `TRUNCATE`, `SET` and `COPY`, are reported as "unchecked". Preparing them succeeds even when the table or column does not exist, so it must not count as a pass.
11. Warn about `UPDATE` or `DELETE` with no `WHERE`. A `WHERE` inside a subquery, text or a comment does not count.
12. A comment `# sqlvouch: ignore` silences that line. The report still lists it as "ignored by comment". The comment works on any line of the call or of the query text.
13. Read settings from `[tool.sqlvouch]` in `pyproject.toml`. Version 0.1 has one setting, `exclude`: extra folders to skip. The database address is not allowed there, because that file is usually committed and the address may contain a password. An unknown setting is a setup error that names it.
14. `--format json` gives machine-readable results with a stable error code for each problem.
15. Never print the database password, including in driver error messages. The documentation tells users to point `check` at a development or test database. Only `preflight` and `apply` are meant for production.

Also expose `check_sql(query_text, database_url)` as a public function that returns structured results. It accepts `:name`, `%s`, `%(name)s` and `$1`; a query that mixes them is "unchecked".

## 5. Acceptance tests
Test database: `users(id serial primary key, name text not null, email text)` and `orders(id serial primary key, user_id int not null references users, total numeric not null)`.

| Case | Expected |
|---|---|
| Correct query | Pass |
| Misspelled column, in SELECT and in UPDATE | Fail, suggest the right name |
| Misspelled table | Fail |
| Plain `execute` with a broken query, no sqlvouch import | Fail |
| Too few or too many values | Fail |
| `user_id: str` where the database needs `int` | Fail as "type mismatch", without claiming it will crash |
| Literal `"5"` where the database needs `int` | Pass |
| `:user_id` query | Passes the check **and** runs |
| `numeric` column declared as `str` | Fail |
| Nullable or LEFT JOIN column declared as not empty | Fail |
| Result columns do not match `returns` | Fail |
| `SELECT count(*)` with `returns=int` | Pass |
| Three broken queries in one project | All three reported |
| `execute` on an object that is not a database | Ignored |
| `UPDATE` and `DELETE` checked | Data unchanged |
| `DELETE` with no `WHERE` | Warning |
| `ALTER` on a table that does not exist | "Unchecked", never "Pass" |
| Line with `# sqlvouch: ignore` | No error, listed as "ignored by comment" |
| A correct query after a broken one | Pass |
| Value whose type PostgreSQL cannot work out | "Unchecked" |
| psycopg2 `IN %s`, SQLite `?` | "Unchecked" |
| `SELCT ...` in a database call | "Unchecked" |
| `SELCT ...` anywhere else in the file | Not reported |
| Nullable column filtered with `IS NOT NULL`, declared as not empty | "Unknown", not a failure |
| `--format json` | Valid JSON with error codes |
| Connection failure | Password not shown |

## 6. What sqlvouch focuses on
Checking code you already have without changing it, checking the values going in, and reporting every problem in one run, including what could not be checked.

## 7. Later, not now
Section 13 gives the version for each item. In order: SQL in `.sql` files and SQLAlchemy `text()`; offline checking; warnings for SQL glued together from text; MySQL, SQLite, SQL Server; editor extension; slow-query and index hints. Also: testing schema changes on a throwaway copy. Sections 8, 9 and 13 come before this list.

Also later: async helpers, enums and other custom types, sample rows, pydantic and `TypedDict`, t-strings. Keep database-specific code behind one adapter interface so these can be added.

## 8. Preflight checks (0.2 and 0.3, not started)
`sqlvouch preflight` checks a data or schema change against the real data before someone runs it. Table structure alone is not enough.

| Change | Check first |
|---|---|
| `UPDATE`, `INSERT` | Rows affected, duplicates, missing parent records, `NOT NULL` and `CHECK` violations |
| `DELETE` | Dependent rows and cascading deletes |
| Add `NOT NULL`, `UNIQUE` or a foreign key | Existing rows that already break it |
| Change a column type | Existing values that cannot be converted |
| Drop or rename | Dependent views and foreign keys, and queries in the code that use it |

Also list triggers on the affected tables and warn about locks.

Results: **will fail**, **risky**, **no problem found** or **can't check**. Never "will pass": data can change before the change runs.

- **0.2:** simple `UPDATE`, `DELETE`, `INSERT` on PostgreSQL.
- **0.3:** `ALTER` and `DROP` on PostgreSQL. SQLTy and Squawk cover some migration risks; our focus is the actual data.

Safety rules:
- `preflight` never runs the change itself, not even with a rollback.
- Read-only transaction with a statement timeout.
- Runs only when asked for. Shows counts, never row data.
- Do not run user-supplied functions while checking; if a condition calls one, answer "can't check".
- Tell users to take a backup before the real change.

## 9. Rehearsal and guarded apply (after preflight)
PostgreSQL first. These are the only commands that run a change, apart from test generation (section 13), which runs only on dev or test databases and always rolls back. `check` and `preflight` never do.

### `sqlvouch rehearse`
- Runs the change on a development database or a fresh copy of production, never on production itself.
- Refuses unless the user marks that database as safe to run on.
- One transaction, `SET CONSTRAINTS ALL IMMEDIATE`, then an explicit rollback.
- Saves a report: the exact statement and values, errors, time taken, rows changed.

### `sqlvouch apply`
- The guarded run on production. Needs a passing rehearsal report for the same statement and values, plus the user's typed confirmation.
- One transaction with `lock_timeout` and `statement_timeout`, and `SET CONSTRAINTS ALL IMMEDIATE`.
- For data changes, commits only if there is no error and the row count matches the expected number. That number comes from a rehearsal on a fresh copy of production. A development database's count is never used: without a fresh copy, the developer must state the expected number, with the preflight count as a guide. Otherwise rolls back.
- Refuses statements that cannot run inside a transaction or be rolled back.

Limits to print in every report: a rollback cannot undo emails or outside calls made by functions or triggers; a matching row count does not prove the right rows changed; other users can be blocked briefly; schema changes have no row count to compare.

## 10. README: the recommended flow
1. `check` your code against a development database.
2. `rehearse` the change there.
3. `preflight` it against production (read-only).
4. `rehearse` it on a fresh copy of production, if you have one.
5. `apply` it, with a backup taken first.

Mark each command with the version that introduces it. Do not show unreleased commands as available.

### If you do not have access
| What you have | What you can do | Not covered |
|---|---|---|
| Only the schema file or migrations | Load it into a local PostgreSQL and `check` | Anything that depends on real data |
| No database credentials, but a CI pipeline | The pipeline holds the credentials and runs `check` and `preflight`. You see the report, never the data | Running the change |
| A colleague with access | They run `preflight` or `rehearse` and share the report | Whatever the report lists as unchecked |

Every report states which database kind it used and what it could not check.

## 11. Build order for 0.1 (done)
Stop after each step so I can review the design and code.
1. Package layout, CI with a PostgreSQL service, acceptance tests written first.
   - Mark the acceptance tests as expected failures (strict). Remove each mark when its feature is built.
   - CI uses the two-table test database (section 5) plus the small data of all nine practice databases.
   - Tests also run as a limited, non-superuser database user, `sqlvouch_limited`. It can connect to and read the practice databases, and a test proves it cannot write or create tables in them.
   - Only `NotImplementedError` counts as an expected failure, so a mistake in a test still fails.
   - One extra CI job runs on PostgreSQL 18.
2. Level 1: scanner, describe, report. This alone is usable.
3. Level 2: `:name` handling and the three helpers.
4. Level 3: `returns=` and empty-value checks.
5. README, published test results (section 15, item 3), TestPyPI, then PyPI as 0.1.0.
6. Demo in `examples/`: an AI agent writes a query and `check_sql` validates it before use.

README opening: the line at the top of this brief, then Level 1. Say that a valid query is not a safe one: a `DELETE` with a wrong but valid `WHERE` passes this check. Say too that a passing check does not prove the app has permission to run the query: PostgreSQL checks table permissions when a query runs, not when it is prepared.

## 12. Rules
- Personal laptop and made-up data only. No employer code or data.
- The name `sqlvouch` on PyPI belongs to this project since 0.1.0.

## 13. Test generation
Helps a developer check that a query does what was meant. The tool cannot know the intent, so a person confirms it.
- Build edge cases from the table structure (no child rows, many child rows, empty values, boundary dates) with made-up rows. Run only on a development or test database marked as safe, never on production, inside a transaction that is always rolled back.
- Flag: rows double-counted by a join, `LEFT JOIN` turned into an inner join by `WHERE`, `NOT IN` with empty values, `LIMIT` without `ORDER BY`, updates that touch no rows or nearly all.
- Ask the developer whether each surprising result is intended, and save confirmed answers as tests.
- AI-suggested cases are optional. Never send real data to a model.
- Hide customer details in reports.
- Measure it: plant known mistakes in sample queries and publish how many are caught.

## 14. Version plan
| Version | Name | Delivers |
|---|---|---|
| 0.1 | Check (released) | Sections 2 to 5 |
| 0.2 | Preflight for data changes | Section 8: `UPDATE`, `DELETE`, `INSERT` |
| 0.3 | Preflight for structure changes | Section 8: `ALTER`, `DROP` |
| 0.4 | Rehearse and guarded apply | Section 9 |
| 0.5 | Test generation | Section 13 |
| 0.6 | Fits more projects | `.sql` files, SQLAlchemy `text()`, offline checking, warnings for glued SQL |
| 0.7 onward | More databases | MySQL, then SQLite and SQL Server, one release each |
| 1.0 | Stable | Settled public interface, editor extension, index and slow-query hints |

## 15. Trust requirements (every release)
1. **Very few false alarms.** Keep a set of correct queries that must all pass. Any false error is a release-blocking bug. When unsure, report "unchecked", not an error.
2. **Say what was not checked.** Every report, in text and JSON, lists each skipped or partly checked query or item and why. A summary never shows "all passed" without the unchecked count.
3. **Publish test results, including misses.** For each release, run planted mistakes and correct queries against several made-up schemas (shop, HR, warehouse). Publish caught, missed and false alarms in the repository.
4. **Test guarded apply very hard before release.** Cover errors, timeouts, lock waits, lost connections before and during commit, row count mismatch, triggers, deferred constraints and statements that cannot be rolled back. Every failure before commit must leave the data unchanged. If the connection drops during commit, report "outcome unknown, check the database", never success or rolled back. Release it as experimental first, after someone else has reviewed the code.
