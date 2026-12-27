"""The ``sqlvouch`` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from sqlvouch import sqltext
from sqlvouch.appsetup import find_setup
from sqlvouch.checker import Database, check_call
from sqlvouch.postgres import Postgres
from sqlvouch.project import find_files, read_exclude
from sqlvouch.resulttypes import ResultTypes
from sqlvouch.results import QueryResult, SetupError, Status, unchecked
from sqlvouch.scanner import FileScan, UnreadableFile, scan_file

NO_ADDRESS = """No database address is set. Type one of these, with your own user and database:

  PowerShell:    $env:DATABASE_URL = "postgresql://user@localhost/app"
  macOS, Linux:  export DATABASE_URL="postgresql://user@localhost/app"

Use a development or test database."""

LABELS: dict[Status, str] = {"pass": "passed", "partial": "partly checked", "fail": "failed", "unchecked": "unchecked", "ignored": "ignored"}  # fmt: skip


@dataclass(frozen=True)
class Located:
    file: str
    line: int
    result: QueryResult
    is_query: bool = True


@dataclass
class Report:
    database: str
    results: list[Located] = field(default_factory=list)
    skipped_folders: list[str] = field(default_factory=list)
    skipped_calls: int = 0

    @property
    def summary(self) -> dict[str, int]:
        counts = Counter(r.result.status for r in self.results)
        warnings = sum(f.level == "warning" for r in self.results for f in r.result.findings)
        return {**{status: counts[status] for status in LABELS}, "warnings": warnings}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command and return its exit code: 0 no errors, 1 query errors, 2 setup errors."""
    parser = argparse.ArgumentParser(prog="sqlvouch", description="Checks your SQL before your code runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check the SQL in the Python files of the current folder")
    check.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    try:
        folder = Path.cwd()
        exclude = read_exclude(folder)
        address = os.environ.get("DATABASE_URL")
        if not address:
            raise SetupError(NO_ADDRESS)
        database = Postgres(address)
        try:
            report = check_folder(folder, exclude, database)
        finally:
            database.close()
    except SetupError as error:
        _print(str(error), sys.stderr)
        return 2
    _print(as_json(report) if args.format == "json" else as_text(report), sys.stdout)
    return 1 if report.summary["fail"] else 0


def check_folder(folder: Path, exclude: set[str], database: Database) -> Report:
    files = find_files(folder, exclude)
    report = Report(database.description, skipped_folders=files.skipped_folders)

    scans: list[tuple[Path, FileScan]] = []
    unreadable: list[Located] = []
    for path in files.paths:
        name = path.relative_to(folder).as_posix()
        try:
            scans.append((path, scan_file(path)))
        except UnreadableFile as error:
            result = unchecked("unreadable-file", f"this file was not checked: {error}")
            unreadable.append(Located(name, error.line, result, is_query=False))

    # Read every file first: one file may create a table, or set up the connection, that another one uses.
    texts = [call.text.value for _, scan in scans for call in scan.calls if call.text]
    created = {name for text in texts for name in sqltext.created_names(sqltext.tokenize(text))}
    result_types = ResultTypes({path: scan.scope for path, scan in scans}, folder)
    setup = find_setup({path.relative_to(folder).as_posix(): scan.tree for path, scan in scans})
    for path, scan in scans:
        name = path.relative_to(folder).as_posix()
        report.skipped_calls += scan.skipped_calls
        for call in scan.calls:
            result, line = check_call(database, call, created, result_types.read(call.returns, path), setup)
            report.results.append(Located(name, line, result))
    report.results = sorted(report.results + unreadable, key=lambda r: (r.file, r.line))
    return report


def as_json(report: Report) -> str:
    results = [
        {"file": r.file, "line": r.line, "status": r.result.status, "findings": [asdict(f) for f in r.result.findings]}
        for r in report.results
    ]
    data = {
        "database": report.database,
        "results": results,
        "summary": report.summary,
        "skipped_folders": report.skipped_folders,
        "skipped_calls": report.skipped_calls,
    }
    return json.dumps(data, indent=2)


def as_text(report: Report) -> str:
    lines = []
    for r in report.results:
        place = f"{r.file}:{r.line}"
        if r.result.status == "ignored":
            lines.append(f"{place}  ignored by comment")
        for finding in r.result.findings:
            label = {"error": "", "warning": "warning: ", "unchecked": "unchecked: "}[finding.level]
            if finding.level == "unchecked" and r.result.status != "unchecked":
                label = "partly checked: "
            lines.append(f"{place}  {label}{finding.message}")
    if lines:
        lines.append("")
    lines.append(f"Checked against {report.database}. No query was run.")
    if any(r.is_query for r in report.results):
        summary = report.summary
        counts = ", ".join(f"{summary[status]} {label}" for status, label in LABELS.items())
        warnings = summary["warnings"]
        lines.append(f"Result: {counts}, {warnings} warning{'' if warnings == 1 else 's'}.")
    else:
        lines.append("No SQL found.")
    if report.skipped_folders:
        lines.append(f"Skipped folders: {', '.join(report.skipped_folders)}")
    calls = "call that does" if report.skipped_calls == 1 else "calls that do"
    lines.append(f"Skipped and not listed: {report.skipped_calls} execute/fetch {calls} not look like SQL.")
    return "\n".join(lines)


def _print(text: str, stream: object) -> None:
    """Print, also on a Windows console that cannot show every character."""
    encoding = getattr(stream, "encoding", None) or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding), file=stream)  # type: ignore[call-overload]
