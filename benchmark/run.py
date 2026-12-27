"""Measure what sqlvouch catches, misses and wrongly reports, and write RESULTS.md.

Takes correct queries, breaks them mechanically, and really runs every one (always rolled back) to see whether it
fails. Then compares that with what ``sqlvouch check`` said. Nothing here decides by itself what is right.

Needs the test database (run the tests once first) and the practice databases. It creates the schemas shop, hr and
warehouse in ``sqlvouch_test`` and removes them again. The practice databases are only read.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import types
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

from cases import CORRECT, HARD, SCHEMAS, Query, Values
from sqlvouch import __version__, cli

HOST = "127.0.0.1"
USER = os.environ.get("PGUSER", "postgres")
IMPORTS = """from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional
from uuid import UUID
from sqlvouch import execute, fetch_all, fetch_one
"""
WRONG_VALUES: list[tuple[str, Any]] = [
    ("int", 5), ("str", "abc"), ("str", "5"), ("bool", True), ("date", dt.date(2026, 1, 1)), ("Decimal", Decimal("1.5")),
    ("list[int]", [1]),
]  # fmt: skip
OUTCOMES = ["error", "unsure", "pass"]


@dataclass(frozen=True)
class Case:
    where: str
    kind: str
    code: str
    query: str
    values: tuple[Any, ...] = ()
    runs_but_wrong: bool = False
    limited_user: bool = False


@dataclass(frozen=True)
class Result:
    case: Case
    problem: str
    """What went wrong when it ran. Empty: it ran and gave what was declared."""
    said: str
    message: str


def main() -> int:
    with connect("postgres", autocommit=True) as lock, connect("sqlvouch_test", autocommit=True) as admin:
        # The same lock as the tests, so the two never use the test database together.
        lock.execute("SET lock_timeout = '200s'")
        lock.execute("SELECT pg_advisory_lock(hashtext('sqlvouch tests'))")
        try:
            for schema, sql in SCHEMAS.items():
                admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema}; SET search_path = {schema}; {sql}".encode())  # fmt: skip
                admin.execute(f"GRANT USAGE ON SCHEMA {schema} TO sqlvouch_limited".encode())
            results = check_and_run(all_cases(names_by_place()))
        finally:
            for schema in SCHEMAS:
                admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE".encode())
        version = f"{admin.info.server_version // 10000}.{admin.info.server_version % 10000}"
    text = report(results, version)
    (Path(__file__).parent.parent / "RESULTS.md").write_text(text, encoding="utf-8", newline="\n")
    print(text.split("## Every miss")[0])
    return 0


def connect(database: str, autocommit: bool = False, schema: str = "") -> psycopg.Connection[Any]:
    options = "-c statement_timeout=20000" + (f" -c search_path={schema}" if schema else "")
    return psycopg.connect(host=HOST, user=USER, dbname=database, autocommit=autocommit, options=options)


def database_and_schema(where: str) -> tuple[str, str]:
    return ("sqlvouch_test", where) if where in SCHEMAS else (where, "")


# --- making the cases ---


def names_by_place() -> dict[str, tuple[set[str], set[str]]]:
    """The table and column names of each database."""
    found = {}
    for where in dict.fromkeys(q.where for q in CORRECT):
        database, schema = database_and_schema(where)
        with connect(database, schema=schema) as conn:
            rows = conn.execute(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = %s"
                " OR (%s = '' AND table_schema NOT IN ('pg_catalog', 'information_schema'))", (schema, schema)
            ).fetchall()  # fmt: skip
        found[where] = ({r[0] for r in rows}, {r[1] for r in rows})
    return found


def all_cases(names: dict[str, tuple[set[str], set[str]]]) -> Iterator[Case]:
    for query in CORRECT:
        yield from both_ways(query, "correct query")
        tables, columns = names[query.where]
        for kind, broken in changes(query, tables, columns):
            yield from both_ways(broken, kind)
    for hard in HARD:
        yield Case("shop", hard.kind, IMPORTS + "\n" + hard.code, "", (), hard.runs_but_wrong, hard.limited_user)


def changes(query: Query, tables: set[str], columns: set[str]) -> Iterator[tuple[str, Query]]:
    words = list(re.finditer(r'(?<![:\w])[A-Za-z_]\w*', query.sql))
    seen = set()
    for word in words:
        name = word.group()
        if name in seen or name not in tables | columns:
            continue
        seen.add(name)
        kind = "table" if name in tables else "column"
        for wrong in (name[:-1], name[0] + name[2:] if len(name) > 3 else name + "x"):
            yield f"misspelled {kind}", replaced(query, word, wrong)
        if kind == "column":
            for other in sorted(columns - {name})[:: max(1, len(columns) // 4)]:
                yield "another column name", replaced(query, word, other)
    for word in words:
        if word.group() in ("FROM", "WHERE", "AND", "ON", "BY", "SET", "VALUES", "JOIN", "INTO"):
            yield "missing SQL word", replaced(query, word, "")
    for mark in re.finditer(r"[,()]", query.sql):
        yield "missing comma or bracket", replaced(query, mark, "")
    if "GROUP BY" in query.sql:
        yield "missing GROUP BY", dataclasses.replace(query, sql=re.sub(r" GROUP BY .*", "", query.sql))
    for name, (hint, _) in query.values.items():
        for wrong_hint, value in WRONG_VALUES:
            if (wrong_hint, value) != query.values[name]:
                values = {**query.values, name: (wrong_hint, value)}
                kind = "other type of value" if wrong_hint != hint else "other value of the same type"
                yield kind, dataclasses.replace(query, values=values)
        without: Values = {k: v for k, v in query.values.items() if k != name}
        yield "value missing", dataclasses.replace(query, values=without)
        yield "wrong value name", dataclasses.replace(query, values={**without, name + "x": query.values[name]})
        with_in = re.sub(rf"= :{name}\b", f"IN :{name}", query.sql)
        if with_in != query.sql:
            yield "list with IN", dataclasses.replace(query, sql=with_in, values={**query.values, name: ("list[int]", [1])})
    yield "value too many", dataclasses.replace(query, values={**query.values, "extra": ("int", 1)})
    for name, hint in (query.fields or {}).items():
        fields = dict(query.fields or {})
        for wrong_hint in ("str", "int", "float", "date"):
            if wrong_hint not in hint:
                yield "wrong field type", dataclasses.replace(query, fields={**fields, name: f"{wrong_hint} | None"})
        if hint.endswith(" | None"):
            yield "field does not allow None", dataclasses.replace(query, fields={**fields, name: hint[:-7]})
        without_field = {k: v for k, v in fields.items() if k != name}
        if without_field:
            yield "field missing", dataclasses.replace(query, fields=without_field)
    if query.fields:
        yield "field too many", dataclasses.replace(query, fields={**query.fields, "extra": "int"})


def replaced(query: Query, found: re.Match[str], new: str) -> Query:
    return dataclasses.replace(query, sql=query.sql[: found.start()] + new + query.sql[found.end() :])


def both_ways(query: Query, kind: str) -> Iterator[Case]:
    """The query with the helpers, and the same query with plain psycopg."""
    arguments = "".join(f", {n}: {hint}" for n, (hint, _) in query.values.items())
    values = tuple(v for _, v in query.values.values())
    gives_rows = query.sql.lstrip().startswith(("SELECT", "WITH")) or "RETURNING" in query.sql
    passed = "".join(f", {n}={n}" for n in query.values)
    row = ""
    if query.fields:
        row = "\n@dataclass\nclass Row:\n" + "".join(f"    {n}: {hint}\n" for n, hint in query.fields.items())
        passed += ", returns=Row"
    helper = "fetch_all" if gives_rows else "execute"
    call = f"{row}\ndef work(conn{arguments}):\n    return {helper}(conn, {query.sql!r}{passed})\n"
    yield Case(query.where, kind, IMPORTS + call, query.sql, values)
    if "field" not in kind and kind != "wrong value name":
        names = re.findall(r"(?<!:):(\w+)", query.sql)
        sql = re.sub(r"(?<!:):(\w+)", "%s", query.sql.replace("%", "%%") if query.values else query.sql)
        order = [n for n in dict.fromkeys(names) if n in query.values]
        order += [n for n in query.values if n not in order]
        tuple_text = f", ({' '.join(n + ',' for n in order)})" if order else ""
        call = f"import psycopg\n\ndef work(conn{arguments}):\n    conn.execute({sql!r}{tuple_text})\n"
        yield Case(query.where, kind, IMPORTS + call, sql, values)


# --- checking and running them ---


def check_and_run(cases: Iterable[Case]) -> list[Result]:
    """Checking and running are independent, so they happen at the same time.

    Cases of one schema always run one after another: together they could block each other and change the result.
    """
    # Some changes give the same code twice.
    unique = {(c.where, c.code, repr(c.values)): c for c in cases}
    by_place: dict[str, list[Case]] = defaultdict(list)
    for case in unique.values():
        by_place[case.where].append(case)
    # Each part is checked as one project. Settings such as ClientCursor count for a whole project, so every case
    # written by hand gets its own. The changed queries contain no such settings.
    parts = []
    for group in by_place.values():
        changed = [c for c in group if c.query]
        parts += [changed[i : i + 150] for i in range(0, len(changed), 150)]
        parts += [[c] for c in group if not c.query]
    with ProcessPoolExecutor(4) as pool:
        running = [pool.submit(run_all, group) for group in by_place.values()]
        checking = [pool.submit(check_all, part) for part in parts]
        problems = [p for job in running for p in job.result()]
        said = [a for job in checking for a in job.result()]
    in_order = [c for group in by_place.values() for c in group]
    return [Result(c, p, *a) for c, p, a in zip(in_order, problems, said)]


def check_all(cases: list[Case]) -> list[tuple[str, str]]:
    """What ``sqlvouch check`` says about each case. All cases are in the same place."""
    database, schema = database_and_schema(cases[0].where)
    option = f"?options=-csearch_path%3D{schema}" if schema else ""
    os.environ["DATABASE_URL"] = f"postgresql://{USER}@{HOST}/{database}{option}"
    said: dict[int, list[dict[str, Any]]] = defaultdict(list)
    before = Path.cwd()
    with tempfile.TemporaryDirectory() as folder:
        for number, case in enumerate(cases):
            (Path(folder) / f"case_{number}.py").write_text(case.code, encoding="utf-8")
        os.chdir(folder)
        try:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = cli.main(["check", "--format", "json"])
        finally:
            os.chdir(before)
    if exit_code not in (0, 1):
        raise RuntimeError(f"sqlvouch could not check {cases[0].where}: {output.getvalue()}")
    for item in json.loads(output.getvalue())["results"]:
        said[int(item["file"][5:-3])].append(item)
    return [summary(said[number]) for number in range(len(cases))]


def run_all(cases: list[Case]) -> list[str]:
    database, schema = database_and_schema(cases[0].where)
    with connect(database, schema=schema) as conn:
        problems = []
        for case in cases:
            if "register_" in case.code:
                # It changes the settings of its connection, so it gets its own.
                with connect(database, schema=schema) as own:
                    problems.append(run(own, case, read_only=not schema))
            else:
                problems.append(run(conn, case, read_only=not schema))
        return problems


def summary(items: list[dict[str, Any]]) -> tuple[str, str]:
    findings = [f for item in items for f in item["findings"]]
    message = "; ".join(f["message"] for f in findings)
    if any(f["level"] == "error" for f in findings):
        return "error", message
    return ("unsure", message or "the query was not found") if findings or not items else ("pass", message)


def run(conn: psycopg.Connection[Any], case: Case, read_only: bool) -> str:
    """Run the code for real, and always undo it. Returns the problem, or an empty text."""
    module = sys.modules["case"] = types.ModuleType("case")
    names = module.__dict__
    try:
        if read_only:
            conn.execute("SET TRANSACTION READ ONLY")
        if case.limited_user:
            conn.execute("SET LOCAL ROLE sqlvouch_limited")
        exec(compile(case.code, "case.py", "exec"), names)
        return unexpected_type(names["work"](conn, *case.values), names)
    except Exception as error:
        return f"{type(error).__name__}: {str(error).splitlines()[0]}"
    finally:
        conn.rollback()


def unexpected_type(result: Any, names: dict[str, Any]) -> str:
    """The helpers do not check every type, so compare the fields with their hints here."""
    for row in result if isinstance(result, list) else [result]:
        if not dataclasses.is_dataclass(row):
            continue
        for field in dataclasses.fields(row):
            value = getattr(row, field.name)
            hint = str(field.type).replace(" | None", "")
            if value is None:
                continue
            expected = list if hint.startswith("list") else eval(hint, names)
            if not isinstance(value, (float, int) if expected is float else expected):
                return f"field {field.name} holds {type(value).__name__}, not {hint}"
            if isinstance(value, list) and None in value:
                return f"field {field.name} holds a list with None in it"
    return ""


# --- the report ---


def report(results: list[Result], postgres: str) -> str:
    changed = [r for r in results if r.case.query]
    by_hand = [r for r in results if not r.case.query]
    broken = [r for r in changed if r.problem]
    working = [r for r in changed if not r.problem]
    misses = [r for r in broken if r.said == "pass"]
    alarms = [r for r in working if r.said == "error"]
    hand_verdicts = Counter(verdict_of(r) for r in by_hand)
    out = [
        "# Test results",
        "",
        f"sqlvouch {__version__}, PostgreSQL {postgres}, Python {sys.version_info.major}.{sys.version_info.minor},"
        f" psycopg {psycopg.__version__}. Written by `python benchmark/run.py`.",
        "",
        f"The script takes {len(CORRECT)} correct queries on made-up data (three schemas: shop, HR and warehouse, and the"
        " nine practice databases). It breaks them mechanically, for example with a misspelled name, a missing comma or a"
        " value of another type. Most are tested twice: with the helpers and with plain psycopg.",
        "",
        "Then it **really runs every one** to see whether it fails, always undoing the changes, and compares that with what"
        " `sqlvouch check` said. Some changes turn out to be harmless, so they count as working queries.",
        "",
        "## Summary",
        "",
        "| When run | Total | Error | Not sure | Pass |",
        "|---|---|---|---|---|",
        row("Fails", broken),
        row("Works", working),
        "",
        f"- **Caught:** {share(broken, 'error')} of the queries that fail.",
        f"- **Missed:** {len(misses)} fail but got a full pass. For {count(broken, 'unsure')} more, sqlvouch said it was not sure.",
        f"- **False alarms:** {share(working, 'error')} of the queries that work got an error.",
        f"- **Hard cases written by hand** ({len(by_hand)}): {hand_verdicts['caught']} caught, {hand_verdicts['**missed**']} missed,"
        f" {hand_verdicts['**false alarm**']} false alarms, {hand_verdicts['not sure']} not sure, {hand_verdicts['right']} rightly passed.",
        "",
        '"Not sure" means partly checked, unchecked, or a warning.',
        "",
        "**Do not read the first percentage as \"finds 98% of all bugs\".** Most of these are simple mistakes that"
        " PostgreSQL itself recognises. The hard cases below show what gets through.".replace("98%", f"{percent(broken, 'error'):.0f}%"),
        "",
        "## Why they were missed or wrongly reported",
        "",
        "| Kind | Cause | Queries |",
        "|---|---|---|",
        *[f"| Missed | {cause} | {n} |" for cause, n in Counter(why_missed(r) for r in misses).most_common()],
        *[f"| False alarm | {cause} | {n} |" for cause, n in Counter(why_alarm(r) for r in alarms).most_common()],
        "",
        "## By kind of change",
        "",
        "| Change | Fails when run | Caught | Not sure | Missed | Works when run | Not sure | False alarms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for kind in dict.fromkeys(r.case.kind for r in changed):
        bad = [r for r in broken if r.case.kind == kind]
        good = [r for r in working if r.case.kind == kind]
        out.append(f"| {kind} | {len(bad)} | {count(bad, 'error')} | {count(bad, 'unsure')} | {count(bad, 'pass')} | {len(good)} | {count(good, 'unsure')} | {count(good, 'error')} |")  # fmt: skip
    out += ["", "## Hard cases written by hand", "",
            "Chosen because they are difficult, so this is not a fair sample of normal code.", "",
            "| Case | When run | sqlvouch said | Verdict |", "|---|---|---|---|"]  # fmt: skip
    for r in by_hand:
        when = "runs, but not as meant" if r.case.runs_but_wrong else f"fails: {cell(r.problem)}" if r.problem else "works"
        out.append(f"| {r.case.kind} | {when} | {cell(r.message) or 'pass'} | {verdict_of(r)} |")
    out += ["", LIMITS]
    out += ["", "## Every miss", "", *listed(misses)]
    out += ["", "## Every false alarm", "", *listed(alarms)]
    return "\n".join(out) + "\n"


def why_missed(r: Result) -> str:
    error = r.problem.split(":")[0]
    if error in ("InvalidTextRepresentation", "InvalidDatetimeFormat"):
        return "A text value that is not a valid date, uuid, true/false..."
    if error in ("ForeignKeyViolation", "UniqueViolation", "NotNullViolation", "CheckViolation"):
        return "The rows break a rule of the table (foreign key, unique, not empty)"
    return "Other"


def why_alarm(r: Result) -> str:
    if " is str, but the query needs " in r.message:
        return 'The value is declared `str` where a number is needed, but this text happened to be a number (`"5"`). Reported on purpose'
    if "arrives as" in r.message or "can be empty" in r.message:
        return "The declared result does not fit the column, but the rows that came back happened to fit"
    return "Other"


def listed(results: list[Result]) -> list[str]:
    if not results:
        return ["None."]
    out = ["| Database | Change | Query | Values | When run | sqlvouch said |", "|---|---|---|---|---|---|"]
    for r in results:
        style = "psycopg" if "import psycopg" in r.case.code else "helper"
        hints = re.findall(r"(\w+: [\w\[\]]+)", re.findall(r"def work\(conn(.*)\):", r.case.code)[0])
        values = ", ".join(f"{h} = {v!r}" for h, v in zip(hints, r.case.values))
        out.append(f"| {r.case.where} | {r.case.kind} ({style}) | `{cell(r.case.query)}` | {cell(values)} | {cell(r.problem) or 'works'} | {cell(r.message) or 'pass'} |")  # fmt: skip
    return out


def verdict_of(r: Result) -> str:
    if r.problem or r.case.runs_but_wrong:
        return {"error": "caught", "unsure": "not sure", "pass": "**missed**"}[r.said]
    return {"error": "**false alarm**", "unsure": "not sure", "pass": "right"}[r.said]


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def count(results: list[Result], said: str) -> int:
    return Counter(r.said for r in results)[said]


def percent(results: list[Result], said: str) -> float:
    return 100 * count(results, said) / max(1, len(results))


def share(results: list[Result], said: str) -> str:
    return f"{count(results, said)} of {len(results)} ({percent(results, said):.1f}%)"


def row(name: str, results: list[Result]) -> str:
    return f"| {name} | {len(results)} | " + " | ".join(str(count(results, o)) for o in OUTCOMES) + " |"


LIMITS = """## Known limits

**sqlvouch cannot see these, and gives a full pass:**
- Anything that depends on the rows: broken table rules, duplicate rows, a number too large for its column, division by zero, `fetch_one` finding several rows.
- Whether your app has permission to run the query.
- Whether the query does what you meant, such as a forgotten join condition or a wrong `WHERE`.

**It says "not sure" or does not see the query at all:**
- Text sent to a date, uuid, enum or similar column.
- With plain psycopg, a value whose type is not visible in the code gets no remark, so its type is not checked.
- If any file in the project uses `psycopg.ClientCursor`: type errors in plain psycopg calls. If any file calls `register_loader`: the result columns of that type. sqlvouch cannot see which connection the setting ends up on. It does not see settings in skipped folders or installed packages.
- SQL built while the program runs, kept on a class, passed to another function, or kept in another file.
- `ALTER`, `CREATE` and other statements that PostgreSQL does not check without running them; several statements in one text.
- `COPY` through `cursor.copy()`, and calls through a renamed method (`run = cur.execute`), are not listed in the report at all.

**It can be wrong about correct code:**
- A `str` value holding a number, where a number is needed.
- Apps that change how psycopg sends a type (`register_dumper`). For `dict` you get a warning that may not apply.
- A column that can be empty in general, but never is for this query.

`# sqlvouch: ignore` silences a line that is wrongly reported.

**Not measured here:** asyncpg, other PostgreSQL versions, and real applications. All queries and data are made up."""


if __name__ == "__main__":
    sys.exit(main())
