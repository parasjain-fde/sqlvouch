"""The demo in ``examples/``, with made-up model replies. The tests do not need Ollama."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

import ask_and_check as demo
import databases as db
from sqlvouch import Finding, QueryResult, check_sql

STORE = db.url("sv_online_store")
EXAMPLES = Path(demo.__file__).parent
WRONG, RIGHT = "SELECT totl FROM payments", "SELECT amount FROM payments"


class Model:
    """Gives the replies in order, and remembers what it was told each time."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.told: list[list[demo.Message]] = []

    def __call__(self, messages: Sequence[demo.Message]) -> str:
        self.told.append(list(messages))
        return self.replies.pop(0)


def check_store(sql: str) -> QueryResult:
    return check_sql(sql, STORE)


def test_model_gets_the_message_and_corrects_its_query() -> None:
    model = Model(f"```sql\n{WRONG}\n```", RIGHT)
    tries = demo.answer("How much?", "Tables", model, check_store)
    assert [(t.sql, t.result.status) for t in tries] == [(WRONG, "fail"), (RIGHT, "pass")]
    assert model.told[0] == [{"role": "system", "content": "Tables"}, {"role": "user", "content": "How much?"}]
    assert model.told[1][:2] == model.told[0]
    assert model.told[1][2]["role"] == "assistant"
    assert 'column "totl" does not exist' in model.told[1][3]["content"]
    assert demo.outcome(tries) == "passed after a correction"


def test_model_gets_three_tries() -> None:
    model = Model(*[WRONG] * 5)
    tries = demo.answer("How much?", "Tables", model, check_store)
    assert (len(tries), demo.outcome(tries)) == (3, "still failing")


def test_text_that_is_not_sql_is_never_passed() -> None:
    tries = demo.answer("How much?", "Tables", Model(*["I cannot help with that."] * 3), check_store)
    assert (len(tries), demo.outcome(tries)) == (3, "not sure")


@pytest.mark.parametrize(
    ("status", "tries", "outcome"),
    [
        ("pass", 1, "passed first time"),
        ("partial", 1, "not sure"),
        ("fail", 3, "still failing"),
        ("unchecked", 3, "not sure"),
    ],
)
def test_outcomes(status: Any, tries: int, outcome: str, capsys: pytest.CaptureFixture[str]) -> None:
    result = QueryResult(status, (Finding("code", "unchecked", "something"),))
    done = demo.answer("How much?", "Tables", Model(*[RIGHT] * 3), lambda sql: result)
    assert (len(done), demo.outcome(done)) == (tries, outcome)
    demo.show(done)
    assert ("sqlvouch: passed" in capsys.readouterr().out) == (status == "pass")


@pytest.mark.parametrize(
    "reply",
    [
        "SELECT 1\n",
        "```sql\nSELECT 1\n```",
        "Here it is:\n```\nSELECT 1\n```\nIt gives 1.\n```sql\nSELECT 2\n```",
        "```sql\nSELECT 1",
    ],
)
def test_sql_is_found_in_the_reply(reply: str) -> None:
    assert demo.find_sql(reply) == "SELECT 1"


def test_model_is_told_names_types_and_foreign_keys_but_no_rows() -> None:
    told = demo.instructions(STORE)
    tables, keys = told.split("Foreign keys:")
    assert "payments(id bigint, order_id bigint, amount numeric(10,2), method text, paid_at timestamp" in tables
    assert len([line for line in tables.splitlines() if line.endswith(")")]) == 7
    assert len([line for line in keys.splitlines() if " -> " in line]) == 8
    assert "order_items.product_id -> products.id" in keys
    with db.connect("sv_online_store") as conn:
        rows = conn.execute("SELECT name, email FROM customers LIMIT 5").fetchall()
    assert [value for row in rows for value in row if value in told] == []


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, dict[str, Any]]]]:
    """Stands in for Ollama. Gives the requests it received."""
    received: list[tuple[str, dict[str, Any]]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"message": {"content": RIGHT}}).encode())

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(demo, "OLLAMA", f"http://127.0.0.1:{server.server_port}")
    yield received
    server.shutdown()
    server.server_close()


def test_whole_demo(
    ollama: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", STORE)
    assert demo.main([]) == 0
    assert "passed first time: 10\n" in capsys.readouterr().out
    chats, [last] = ollama[:-1], ollama[-1:]
    assert [body["messages"][1]["content"] for _, body in chats] == demo.QUESTIONS
    assert {body["model"] for _, body in chats} == {demo.MODEL}
    assert last == ("/api/generate", {"model": demo.MODEL, "keep_alive": 0})


def test_says_what_to_do_when_it_cannot_run(
    ollama: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert demo.main([]) == 2
    assert "Set DATABASE_URL" in capsys.readouterr().err
    monkeypatch.setenv("DATABASE_URL", db.url("sv_retail_bank"))
    assert demo.main([]) == 2
    assert "sv_online_store" in capsys.readouterr().err
    monkeypatch.setenv("DATABASE_URL", STORE)
    monkeypatch.setattr(demo, "OLLAMA", "http://127.0.0.1:1")
    assert demo.main([]) == 2
    assert "Is it running?" in capsys.readouterr().err
    assert ollama == []


def test_readme_shows_the_saved_run() -> None:
    readme = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    saved = (EXAMPLES / "example-run.txt").read_text(encoding="utf-8")
    shown = re.search(r"^```text\n(.*?)^```$", readme, re.DOTALL | re.MULTILINE)
    assert shown and shown[1] in saved
    for outcome in demo.OUTCOMES:
        number = re.search(rf"^{outcome}: (\d+)$", saved, re.MULTILINE)
        assert number and f"| {outcome} | {number[1]} |" in readme


def test_saved_queries_still_get_the_same_result() -> None:
    saved = (EXAMPLES / "example-run.txt").read_text(encoding="utf-8")
    tries = re.findall(r"^Try \d:\n(.*?)^sqlvouch: ([a-z ]+)$", saved, re.DOTALL | re.MULTILINE)
    assert len(tries) == 11
    assert [demo.WORDS[check_store(sql).status] for sql, _ in tries] == [word for _, word in tries]
