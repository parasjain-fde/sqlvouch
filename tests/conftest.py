from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from psycopg import sql

import databases as db
from sqlvouch.cli import main


@pytest.fixture(scope="session")
def limited_password() -> Iterator[str]:
    """Build the test database and the limited user. The password is new on every run and never saved."""
    password = secrets.token_urlsafe(24)
    with db.connect("postgres", autocommit=True) as admin:
        # Two test runs at once would change each other's password and tables.
        admin.execute("SET lock_timeout = '60s'")
        admin.execute("SELECT pg_advisory_lock(hashtext('sqlvouch tests'))")
        db.prepare_limited_user(admin, password)
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db.TEST_DB,)).fetchone():
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db.TEST_DB)))
        with db.connect(db.TEST_DB) as conn:
            conn.execute((Path(__file__).parent / "schema.sql").read_bytes())
        for name in [db.TEST_DB, *db.PRACTICE_DBS]:
            db.grant_read_access(name)
        yield password
        admin.execute(sql.SQL("ALTER ROLE {} PASSWORD NULL").format(sql.Identifier(db.LIMITED)))


@pytest.fixture(params=["admin", "limited"])
def login(request: pytest.FixtureRequest, limited_password: str) -> dict[str, Any]:
    """Runs a test twice: as the owner, and as a user who can only read."""
    return {} if request.param == "admin" else {"user": db.LIMITED, "password": limited_password}


@pytest.fixture
def database_url(login: dict[str, Any]) -> str:
    return db.url(db.TEST_DB, **login)


@dataclass
class Report:
    """What one run of ``sqlvouch check --format json`` printed."""

    exit_code: int
    results: list[dict[str, Any]]
    skipped_folders: list[str]
    skipped_calls: int
    text: str

    @property
    def only(self) -> dict[str, Any]:
        assert len(self.results) == 1, self.text
        return self.results[0]

    def codes(self) -> list[str]:
        return [f["code"] for r in self.results for f in r["findings"]]


@dataclass
class Project:
    """A small made-up project folder to check."""

    folder: Path
    monkeypatch: pytest.MonkeyPatch
    capsys: pytest.CaptureFixture[str]

    def write(self, code: str, name: str = "app.py") -> None:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")

    def run(self, *args: str) -> tuple[int, str, str]:
        exit_code = main(["check", *args])
        out, err = self.capsys.readouterr()
        return exit_code, out, err

    def check_folder(self) -> Report:
        exit_code, out, _ = self.run("--format", "json")
        data = json.loads(out)
        return Report(exit_code, data["results"], data["skipped_folders"], data["skipped_calls"], out)

    def check(self, code: str) -> Report:
        self.write(code)
        return self.check_folder()

    def check_query(self, query: str, args: str = "") -> Report:
        """Check one plain psycopg call, with no sqlvouch import."""
        return self.check(f"import psycopg\n\ndef work(conn, a, b):\n    return conn.execute({query!r}{args})\n")


@pytest.fixture
def empty_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Project:
    """A project with no database address set."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return Project(tmp_path, monkeypatch, capsys)


@pytest.fixture
def project(empty_project: Project, database_url: str) -> Project:
    empty_project.monkeypatch.setenv("DATABASE_URL", database_url)
    return empty_project
