"""An AI agent writes SQL, and sqlvouch checks it. The SQL is never run.

The model runs on your own computer with Ollama. See the README in this folder.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg

from sqlvouch import QueryResult, SetupError, check_sql

MODEL = "qwen2.5-coder:1.5b"
OLLAMA = "http://127.0.0.1:11434"
TRIES = 3
# Small limits, so that it also runs on a laptop without a graphics card.
OPTIONS = {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": 400}

QUESTIONS = [
    "How many customers do we have?",
    "Which 10 products in stock cost the most?",
    "How many products are in each category? Show the category name.",
    "How many customers have their default address in each city?",
    "Which orders were placed in March 2026? Show the customer's name.",
    "How much money was received through each payment method?",
    "Which customers have never placed an order?",
    "Which 5 products sold the most units?",
    "Which 10 delivered orders had the highest total value?",
    "What were the total sales for each month and category in 2026, without cancelled orders?",
]

INSTRUCTIONS = """\
You write PostgreSQL queries. Answer the question with one SQL query.
Reply with the SQL only, without an explanation.
Use only these tables and columns:

{tables}

Foreign keys:

{foreign_keys}"""

CORRECTION = """\
The query was checked against the database. The checker says:
{messages}
Write the corrected query. Reply with the SQL only."""

TABLES = """
    SELECT c.relname, string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod), ', ' ORDER BY a.attnum)
    FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
    WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
    GROUP BY c.relname ORDER BY c.relname"""

# Every foreign key in this database has one column.
FOREIGN_KEYS = """
    SELECT f.relname, fa.attname, t.relname, ta.attname
    FROM pg_constraint k
    JOIN pg_class f ON f.oid = k.conrelid JOIN pg_attribute fa ON fa.attrelid = f.oid AND fa.attnum = k.conkey[1]
    JOIN pg_class t ON t.oid = k.confrelid JOIN pg_attribute ta ON ta.attrelid = t.oid AND ta.attnum = k.confkey[1]
    WHERE k.contype = 'f' AND k.connamespace = 'public'::regnamespace
    ORDER BY f.relname, fa.attnum"""

Message = dict[str, str]
Ask = Callable[[Sequence[Message]], str]
Check = Callable[[str], QueryResult]


class DemoError(Exception):
    """The demo cannot run. The message says what to do."""


@dataclass(frozen=True)
class Try:
    sql: str
    result: QueryResult


def instructions(database_url: str) -> str:
    """What the model is told about the database: names, types and foreign keys, but no rows."""
    with psycopg.connect(database_url) as conn:
        conn.read_only = True
        tables = [f"{name}({columns})" for name, columns in conn.execute(TABLES)]
        keys = [f"{table}.{column} -> {other}.{key}" for table, column, other, key in conn.execute(FOREIGN_KEYS)]
    if not any(line.startswith("order_items(") for line in tables):
        raise DemoError("The questions are about the practice database sv_online_store. Put it in DATABASE_URL.")
    return INSTRUCTIONS.format(tables="\n".join(tables), foreign_keys="\n".join(keys))


def call_ollama(path: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(OLLAMA + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    # No proxy: everything stays on this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=600) as response:
            answer: dict[str, Any] = json.load(response)
            return answer
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise DemoError(f"The model is missing. Run: ollama pull {MODEL}") from None
        raise DemoError(f"Ollama answered with an error: {error.read().decode(errors='replace')}") from None
    except OSError as error:
        raise DemoError(f"No answer from Ollama at {OLLAMA}. Is it running? ({error})") from None


def ask_model(messages: Sequence[Message]) -> str:
    body = {"model": MODEL, "messages": list(messages), "stream": False, "options": OPTIONS}
    return str(call_ollama("/api/chat", body)["message"]["content"])


def find_sql(reply: str) -> str:
    """The first code block, or the whole reply if there is none."""
    block = re.search(r"```[a-zA-Z]*\s*\n(.*?)(?:```|\Z)", reply, re.DOTALL)
    return (block[1] if block else reply).strip()


def answer(question: str, told: str, ask: Ask, check: Check) -> list[Try]:
    """Let the model try until a query passes, the checker is not sure, or the tries are used up."""
    messages = [{"role": "system", "content": told}, {"role": "user", "content": question}]
    tries: list[Try] = []
    while True:
        reply = ask(messages)
        sql = find_sql(reply)
        result = check(sql)
        tries.append(Try(sql, result))
        if result.status in ("pass", "partial") or len(tries) == TRIES:
            return tries
        problems = "\n".join(f"- {finding.message}" for finding in result.findings)
        messages += [
            {"role": "assistant", "content": reply},
            {"role": "user", "content": CORRECTION.format(messages=problems)},
        ]


def outcome(tries: Sequence[Try]) -> str:
    status = tries[-1].result.status
    if status == "pass":
        return "passed first time" if len(tries) == 1 else "passed after a correction"
    return "still failing" if status == "fail" else "not sure"


OUTCOMES = ["passed first time", "passed after a correction", "still failing", "not sure"]
WORDS = {"pass": "passed", "partial": "not sure", "fail": "failed", "unchecked": "not sure"}


def show(tries: Sequence[Try]) -> None:
    for number, one in enumerate(tries, 1):
        print(f"\nTry {number}:")
        print("\n".join(f"    {line}" for line in one.sql.splitlines()))
        print(f"sqlvouch: {WORDS[one.result.status]}")
        for finding in one.result.findings:
            print(f"  - {finding.message}")


def run(numbers: Sequence[int], told: str, ask: Ask, check: Check) -> None:
    outcomes = []
    for number in numbers:
        print(f"\n=== Question {number}: {QUESTIONS[number - 1]}")
        start = time.monotonic()
        tries = answer(QUESTIONS[number - 1], told, ask, check)
        show(tries)
        outcomes.append(outcome(tries))
        print(f"Outcome: {outcomes[-1]} ({time.monotonic() - start:.0f} seconds)", flush=True)
    print("\n=== Summary")
    for name in OUTCOMES:
        print(f"{name}: {outcomes.count(name)}")
    print("No query was run. A query that passed may still not answer the question.")


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="An AI agent writes SQL, and sqlvouch checks it.")
    parser.add_argument("--question", type=int, choices=range(1, len(QUESTIONS) + 1), help="ask only this one")
    parser.add_argument("--show-prompt", action="store_true", help="print what the model is told, and stop")
    options = parser.parse_args(arguments)
    try:
        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            raise DemoError("Set DATABASE_URL to the address of the practice database sv_online_store.")
        check_sql("SELECT 1", database_url)  # says clearly what is wrong if the database cannot be reached
        told = instructions(database_url)
        if options.show_prompt:
            print(told)
            return 0
        numbers = [options.question] if options.question else range(1, len(QUESTIONS) + 1)
        print(f"Model: {MODEL}, on this computer")
        try:
            run(numbers, told, ask_model, lambda sql: check_sql(sql, database_url))
        finally:
            free_memory()
        return 0
    except (DemoError, SetupError) as error:
        print(error, file=sys.stderr)
        return 2


def free_memory() -> None:
    """Take the model out of memory now, instead of after five minutes."""
    try:
        call_ollama("/api/generate", {"model": MODEL, "keep_alive": 0})
    except DemoError:
        pass


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
