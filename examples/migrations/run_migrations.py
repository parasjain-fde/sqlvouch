"""Nine migrations and 90 older queries: which queries really break, and what sqlvouch says about each.

It works only on copies that it makes itself, called ``vouchtmp_...``, and deletes them at the end.
See the README in this folder.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any, Optional

import psycopg
from psycopg import sql

HERE = Path(__file__).parent
SCHEMAS = {p.stem[3:]: p for p in sorted((HERE.parent.parent / "testbeds").glob("0*.sql"))}
PREFIX = "vouchtmp_"
SERVER = f"postgresql://{os.environ.get('PGUSER', 'postgres')}@127.0.0.1:{os.environ.get('PGPORT', '5432')}/"
AT_ONCE = 3

Query = Callable[[psycopg.Connection[Any]], psycopg.Cursor[Any]]


@dataclass(frozen=True)
class Outcome:
    """What happened when a query was really run."""

    error: Optional[str]
    result: Any = None


@dataclass(frozen=True)
class Result:
    database: str
    query: str
    line: int
    before: Outcome
    after: Outcome
    status: str
    messages: tuple[str, ...]

    @property
    def verdict(self) -> str:
        if self.after.error:
            return {"fail": "caught", "partial": "not sure", "pass": "missed"}[self.status]
        return {"fail": "false alarm", "partial": "works, not sure", "pass": "works, passed"}[self.status]

    @property
    def changed(self) -> bool:
        """The query still works, but no longer gives the same result."""
        return not self.after.error and self.after.result != self.before.result


def connect(database: str, autocommit: bool = False) -> psycopg.Connection[Any]:
    return psycopg.connect(SERVER + database, autocommit=autocommit)


def queries(name: str) -> dict[str, tuple[Query, int, int]]:
    """Each function in ``app.py``, with its first and last line."""
    path = HERE / name / "app.py"
    spec = importlib.util.spec_from_file_location(f"app_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    functions = [part for part in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(part, ast.FunctionDef)]
    return {f.name: (getattr(module, f.name), f.lineno, f.end_lineno or f.lineno) for f in functions}


def really_run(name: str) -> dict[str, Outcome]:
    """Run each query in its own transaction, and undo it."""
    outcomes = {}
    with connect(PREFIX + name) as conn:
        conn.execute("SET statement_timeout = '30s'")
        conn.commit()
        for query, (call, _, _) in queries(name).items():
            try:
                cursor = call(conn)
                if (cursor.statusmessage or "").startswith("SELECT"):
                    result: Any = sorted(map(repr, cursor.fetchall()))
                else:  # new rows get new numbers each time, so only their count is compared
                    result = cursor.rowcount
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")  # rules that are otherwise checked on commit
                outcomes[query] = Outcome(None, result)
            except psycopg.Error as error:
                outcomes[query] = Outcome(f"{type(error).__name__}: {str(error).splitlines()[0]}")
            finally:
                conn.rollback()
    return outcomes


def ask_sqlvouch(name: str, *options: str) -> str:
    """The output of ``sqlvouch check`` for the folder of this database."""
    command = [sys.executable, "-c", "import sys; from sqlvouch.cli import main; sys.exit(main(sys.argv[1:]))"]
    env = {**os.environ, "DATABASE_URL": SERVER + PREFIX + name, "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run(
        [*command, "check", *options], cwd=HERE / name, env=env, capture_output=True, text=True, encoding="utf-8"
    )
    if done.returncode not in (0, 1):
        raise RuntimeError(done.stderr)
    return done.stdout


def create(name: str) -> None:
    with connect("postgres", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(PREFIX + name)))
    with connect(PREFIX + name) as conn:
        conn.execute(SCHEMAS[name].read_bytes())


def migrate(name: str) -> None:
    with connect(PREFIX + name) as conn:
        conn.execute((HERE / name / "migration.sql").read_bytes())


def drop(name: str) -> None:
    with connect("postgres", autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(PREFIX + name)))


def examine(name: str) -> list[Result]:
    create(name)
    before = really_run(name)
    migrate(name)
    after = really_run(name)
    report = json.loads(ask_sqlvouch(name, "--format", "json"))["results"]
    results = []
    for query, (_, first, last) in queries(name).items():
        [said] = [r for r in report if first <= r["line"] <= last]
        messages = tuple(finding["message"] for finding in said["findings"])
        results.append(Result(name, query, said["line"], before[query], after[query], said["status"], messages))
    return results


def examine_all(keep: bool = False) -> list[Result]:
    with connect("postgres") as conn:
        found = conn.execute("SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (PREFIX,)).fetchall()
    if found:
        raise SystemExit(f"There are already databases called {PREFIX}... Delete them first with --drop.")
    with ThreadPoolExecutor(AT_ONCE) as pool:
        try:
            return [result for results in pool.map(examine, SCHEMAS) for result in results]
        finally:
            if not keep:
                list(pool.map(drop, SCHEMAS))


COLUMNS: list[tuple[str, Callable[[Result], bool]]] = [
    ("Queries", lambda r: True),
    ("Really broken", lambda r: bool(r.after.error)),
    ("Caught", lambda r: r.verdict == "caught"),
    ("Not sure", lambda r: r.verdict == "not sure"),
    ("Missed", lambda r: r.verdict == "missed"),
    ("False alarms", lambda r: r.verdict == "false alarm"),
    ("Works, but not sure", lambda r: r.verdict == "works, not sure"),
    ("Works, but another result", lambda r: r.changed),
]


def summary(results: Sequence[Result]) -> str:
    def row(title: str, some: Sequence[Result]) -> str:
        return f"| {title} | " + " | ".join(str(sum(map(counts, some))) for _, counts in COLUMNS) + " |"

    lines = ["| Database | " + " | ".join(title for title, _ in COLUMNS) + " |", "|---" * (len(COLUMNS) + 1) + "|"]
    lines += [row(name, [r for r in results if r.database == name]) for name in SCHEMAS]
    return "\n".join([*lines, row("**Total**", results)])


def first_difference(before: Any, after: Any) -> tuple[str, str]:
    """The first row that is not the same, or the two counts of a statement that changes rows."""
    if isinstance(before, list) and isinstance(after, list):
        for old, new in zip_longest(before, after, fillvalue="no row"):
            if old != new:
                return old, new
    return str(before), str(after)


def details(results: Sequence[Result]) -> str:
    """All results, as Markdown."""
    parts = ["## Missed\n\nThese queries fail, but sqlvouch passed them.\n"]
    missed = [r for r in results if r.verdict == "missed"]
    parts += [f"- `{r.database}/app.py:{r.line}` {r.query}: `{r.after.error}`" for r in missed]
    parts += ["\n## Silent changes\n\nThese queries still work, but give another result. sqlvouch cannot see this."]
    parts += ["The table shows the first row that differs.\n"]
    parts += ["| Query | Before | After |\n|---|---|---|"]
    for r in results:
        if r.changed:
            before, after = first_difference(r.before.result, r.after.result)
            parts += [f"| `{r.database}/app.py:{r.line}` {r.query} | `{before}` | `{after}` |"]
    parts += ["\n## Every result"]
    words = {"pass": "passed", "partial": "not sure", "fail": "failed"}
    for name in SCHEMAS:
        title = (HERE / name / "migration.sql").read_text(encoding="utf-8").splitlines()[0][3:]
        links = f"[migration]({name}/migration.sql) and the [queries]({name}/app.py)"
        parts += [f"\n### {name}\n\n{title} See the {links}.\n"]
        parts += ["| Line | Query | Really run after the migration | sqlvouch said | Verdict |\n|---|---|---|---|---|"]
        for r in results:
            if r.database == name:
                real = r.after.error or ("works, **another result**" if r.changed else "works, same result")
                said = ": ".join([words[r.status], *r.messages])
                parts += [f"| {r.line} | {r.query} | {real} | {said} | {r.verdict} |"]
    return "\n".join(parts)


def main(arguments: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run nine migrations on copies, and check 90 older queries.")
    parser.add_argument("--write", action="store_true", help="save the results in results.md")
    parser.add_argument("--keep", action="store_true", help="do not delete the copies at the end")
    parser.add_argument("--drop", action="store_true", help="only delete the copies")
    options = parser.parse_args(arguments)
    if options.drop:
        for name in SCHEMAS:
            drop(name)
        return 0
    results = examine_all(options.keep)
    broken_before = [f"{r.database} {r.query}: {r.before.error}" for r in results if r.before.error]
    if broken_before:
        print("These queries already failed before the migration:", *broken_before, sep="\n")
        return 1
    print(summary(results))
    if options.write:
        text = (
            "# Results\n\nWritten by `run_migrations.py --write`. What it shows, and what it does not: see the "
            f"[README](README.md).\n\n{summary(results)}\n\n{details(results)}\n"
        )
        (HERE / "results.md").write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
