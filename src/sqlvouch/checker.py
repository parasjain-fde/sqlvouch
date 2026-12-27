"""Check one query against a database, without ever running it."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Optional, Protocol

from sqlvouch import sqltext
from sqlvouch.postgres import Postgres, Problem
from sqlvouch.results import Finding, QueryResult, checked, unchecked
from sqlvouch.scanner import Call, Values
from sqlvouch.sqltext import Converted, PlaceholderError


class Database(Protocol):
    """What the checker needs from a database. ``Postgres`` is the only one for now."""

    description: str

    def check(self, query: Converted, created: Collection[str]) -> Optional[Problem]: ...

    def close(self) -> None: ...


BUILT_AT_RUNTIME = unchecked("built-at-runtime", "the query is built while the program runs, so it cannot be read here")
OTHER_DRIVER = unchecked(
    "other-driver", "this file imports another database library, and it is not clear which one this call uses"
)


def check_sql(query_text: str, database_url: str) -> QueryResult:
    """Check one query against the database at ``database_url``. The query is never run.

    Values may be written as ``:name``, ``%s``, ``%(name)s`` or ``$1``.
    Raises ``SetupError`` if the database cannot be reached.
    """
    database = Postgres(database_url)
    try:
        tokens = sqltext.tokenize(query_text)
        kind = sqltext.classify(tokens, near_database=True)
        if kind != "rows":
            return _not_checkable(kind)
        styles = {t.kind for t in tokens} & {"percent", "colon", "dollar"}
        if len(styles) > 1:
            return unchecked("mixed-value-styles", "the query mixes different ways of writing values")
        try:
            if "percent" in styles:
                query = sqltext.convert_percent(query_text)
            elif "colon" in styles:
                query = sqltext.convert_colons(query_text, tokens)
            else:
                query = Converted(query_text)
        except PlaceholderError as error:
            return checked([Finding("bad-placeholder", "error", str(error))])
        result, _ = _ask(database, query, (), [])
        return result
    finally:
        database.close()


def check_call(database: Database, call: Call, created: Collection[str]) -> tuple[QueryResult, int]:
    """Check one call from a Python file. Also returns the line to show."""
    if call.ignored:
        return QueryResult("ignored"), call.line
    if call.other_file_name:
        message = f"{call.other_file_name} comes from another file, which sqlvouch does not follow"
        return unchecked("in-another-file", message), call.line
    if call.text is None:
        return BUILT_AT_RUNTIME, call.line
    if call.kind != "rows":
        return _not_checkable(call.kind), call.line
    if call.style == "unknown":
        return OTHER_DRIVER, call.line

    text = call.text.value
    numbered = sqltext.highest_dollar(sqltext.tokenize(text))
    findings: list[Finding] = []
    if call.style == "asyncpg":
        query = Converted(text)
        findings += _compare_values(call.values, numbered, None)
    elif numbered and "%" not in text:
        query = Converted(text)
        findings.append(Finding("raw-cursor", "unchecked", "$1 only works in psycopg with a RawCursor"))
        findings += _compare_values(call.values, numbered, None)
    elif not call.values:
        return _check_without_values(database, call, text, created)
    else:
        try:
            query = sqltext.convert_percent(text)
        except PlaceholderError as error:
            if all(v.count is None and v.names is None for v in call.values):  # perhaps None is passed
                return unchecked("values-not-visible", f"if values are passed here, {error}"), call.line
            return checked([Finding("bad-placeholder", "error", str(error))]), call.line
        findings += _compare_values(call.values, len(query.written), query.names)
    return _ask(database, query, created, findings, call)


def _check_without_values(
    database: Database, call: Call, text: str, created: Collection[str]
) -> tuple[QueryResult, int]:
    """Without values, psycopg sends the text as it is, so a ``%s`` in it is a mistake."""
    result, line = _ask(database, Converted(text), created, [], call)
    waiting = [t for t in sqltext.tokenize(text) if t.kind == "percent"]
    if waiting and any(f.code == "syntax-error" for f in result.findings):
        needed = len({t.text for t in waiting if t.text != "%s"}) + sum(t.text == "%s" for t in waiting)
        message = f"the query needs {_values(needed)}, but none are passed"
        return checked([Finding("wrong-value-count", "error", message)]), call.line
    return result, line


def _ask(
    database: Database, query: Converted, created: Collection[str], findings: Sequence[Finding],
    call: Optional[Call] = None,
) -> tuple[QueryResult, int]:  # fmt: skip
    line = call.line if call else 1
    try:
        query.sql.encode()
    except UnicodeEncodeError:
        return unchecked("unusable-text", "the text has characters that cannot be sent to a database"), line
    if "\0" in query.sql:
        return unchecked("unusable-text", "the text has a zero character, which PostgreSQL does not accept"), line

    problem = database.check(query, created)
    if problem is not None:
        if call and call.text and problem.position is not None and call.text.lines:
            line = call.text.lines[min(problem.position, len(call.text.lines) - 1)]
        if problem.finding.level == "unchecked" and not any(f.level == "error" for f in findings):
            return QueryResult("unchecked", (problem.finding,)), line
        findings = [problem.finding, *findings]
    findings = [*findings, *_missing_where(query.sql)]
    return checked(findings), line


def _missing_where(sql: str) -> list[Finding]:
    effect = {"UPDATE": "changes", "DELETE": "deletes"}
    return [
        Finding("no-where", "warning", f"{word} has no WHERE, so it {effect[word]} every row")
        for word in sqltext.statements_without_where(sqltext.tokenize(sql))
    ]


def _compare_values(passed: Sequence[Values], needed: int, names: Optional[Sequence[str]]) -> list[Finding]:
    """Compare the values a query needs with the values in the call. Reports the first row that is wrong."""
    hidden = False
    for values in passed or [Values(count=0)]:
        where = f" in row {values.row}" if values.row else ""
        if values.names is not None:
            if names is None and needed:
                return [_wrong_name(f"values are passed by name{where}, but the query uses %s")]
            missing = [n for n in names or () if n not in values.names]
            if missing:
                return [_wrong_name(f"no value is passed for {' and '.join(missing)}{where}")]
        elif values.count is not None:
            if names is not None:
                return [_wrong_name(f"the query needs values by name ({', '.join(names)}), but they are in a list")]
            if values.count != needed:
                given = "1 is" if values.count == 1 else f"{values.count or 'none'} are"
                message = f"the query needs {_values(needed)}, but {given} passed{where}"
                return [Finding("wrong-value-count", "error", message)]
        else:
            hidden = True
    if hidden:
        message = "the values passed are not visible here, so they were not compared with the query"
        return [Finding("values-not-visible", "unchecked", message)]
    return []


def _wrong_name(message: str) -> Finding:
    return Finding("wrong-value-name", "error", message)


def _values(count: int) -> str:
    return f"{count or 'no'} value{'' if count == 1 else 's'}"


def _not_checkable(kind: sqltext.TextKind) -> QueryResult:
    if kind == "several":
        return unchecked("several-statements", "several statements in one text cannot be checked")
    if kind == "misspelled":
        return unchecked("looks-like-sql", "this looks like SQL, but the first word is not an SQL word")
    if kind == "not-sql":
        return unchecked("not-sql", "this does not look like SQL")
    message = "PostgreSQL does not check this kind of statement without running it"
    return unchecked("statement-not-checkable", message)
