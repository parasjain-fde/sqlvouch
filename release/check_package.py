"""Try the finished package the way a user would. Run it with the Python of a clean environment where only it is installed.

    python release/check_package.py dist

Needs DATABASE_URL. It works on any PostgreSQL database, because it only reads PostgreSQL's own tables.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from importlib.metadata import distributions, version
from pathlib import Path

import psycopg

import sqlvouch

CODE = '''from dataclasses import dataclass
from sqlvouch import execute, fetch_all, fetch_one

@dataclass
class Database:
    datname: str

def good(conn, name: str):
    return fetch_one(conn, "SELECT datname FROM pg_database WHERE datname = :name", returns=Database, name=name)

def bad(conn):
    return fetch_all(conn, "SELECT datnme FROM pg_database")
'''


def main() -> None:
    check_files(Path(sys.argv[1]).resolve())
    installed = Path(sqlvouch.__file__).resolve()
    assert Path(sys.prefix).resolve() in installed.parents, f"this tests {installed}, not the installed package"
    extra = {d.metadata["Name"].lower() for d in distributions()} & {"pytest", "mypy", "hatchling"}
    assert not extra, f"not a clean environment: {extra}"
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "app.py").write_text(CODE, encoding="utf-8")
        check_command(folder)
        check_helpers(folder)
    print(f"sqlvouch {version('sqlvouch')} works on Python {sys.version.split()[0]}")


def check_files(dist: Path) -> None:
    """Only the library may be inside: no tests, notes, databases or settings."""
    [wheel], [source] = dist.glob("*.whl"), dist.glob("*.tar.gz")
    with zipfile.ZipFile(wheel) as z:
        strange = [n for n in z.namelist() if not re.match(r"sqlvouch/(\w+\.py|py\.typed)$|sqlvouch-[^/]+\.dist-info/", n)]
        assert "sqlvouch/py.typed" in z.namelist()
    with tarfile.open(source) as t:
        names = [n.split("/", 1)[1] for n in t.getnames() if "/" in n]
    allowed = r"src/sqlvouch/(\w+\.py|py\.typed)$|(README\.md|LICENSE|pyproject\.toml|PKG-INFO|\.gitignore)$"
    strange += [n for n in names if not re.match(allowed, n)]
    assert not strange, f"unexpected files in the package: {strange}"


def check_command(folder: str) -> None:
    command = Path(sys.executable).with_name("sqlvouch.exe" if os.name == "nt" else "sqlvouch")
    done = subprocess.run([str(command), "check"], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "datnme" in done.stdout and "datname" in done.stdout, done.stdout


def check_helpers(folder: str) -> None:
    sys.path.insert(0, folder)
    import app  # type: ignore[import-not-found]

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        assert app.good(conn, "postgres") == app.Database("postgres")
        assert app.good(conn, "no such database") is None


if __name__ == "__main__":
    main()
