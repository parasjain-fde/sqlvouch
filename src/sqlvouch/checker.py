"""Check one query against a database, without ever running it."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace
from typing import Optional, Protocol

from sqlvouch import sqltext
from sqlvouch.appsetup import AppSetup
from sqlvouch.postgres import Answer, Postgres, ResultColumn
from sqlvouch.resulttypes import Hint, ResultType
from sqlvouch.results import Finding, QueryResult, checked, unchecked
from sqlvouch.scanner import Call, Values
from sqlvouch.sqltext import Converted, PlaceholderError
from sqlvouch.valuetypes import PyType


class Database(Protocol):
    """What the checker needs from a database. ``Postgres`` is the only one for now."""

    description: str

    def check(
        self, query: Converted, created: Collection[str], types: Optional[Sequence[Optional[PyType]]] = None
    ) -> Answer: ...

    def result_columns(self, query: Converted, answer: Answer) -> list[ResultColumn]: ...

    def close(self) -> None: ...


BUILT_AT_RUNTIME = unchecked("built-at-runtime", "the query is built while the program runs, so it cannot be read here")
OTHER_DRIVER = unchecked(
    "other-driver", "this file imports another database library, and it is not clear which one this call uses"
)


NO_SETUP = AppSetup()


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


def check_call(
    database: Database, call: Call, created: Collection[str], returns: Optional[ResultType] = None,
    setup: AppSetup = NO_SETUP,
) -> tuple[QueryResult, int]:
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
    if call.style == "helper":
        return _check_helper(database, call, text, created, returns, setup)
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
    return _ask(database, query, created, findings, call, setup=setup)


def _check_helper(
    database: Database, call: Call, text: str, created: Collection[str], returns: Optional[ResultType], setup: AppSetup
) -> tuple[QueryResult, int]:
    if call.missing_position:
        message = f"write the connection and the query first, without names: {call.helper}(conn, query, ...)"
        return checked([Finding("wrong-value-name", "error", message)]), call.line
    tokens = sqltext.tokenize(text)
    values = call.values[0]
    hidden = values.names is None and values.count is None
    mistake = sqltext.mistake_in_helper_call(tokens, None if values.names is None else sorted(values.names))
    if mistake and mistake[0] != "wrong-value-name":
        return checked([Finding(mistake[0], "error", mistake[1])]), call.line
    findings = [Finding(mistake[0], "error", mistake[1])] if mistake else []
    if values.count is not None:
        findings = [_wrong_name("pass values by name, such as user_id=5")]
    elif hidden and any(t.kind == "colon" for t in tokens):
        findings = _compare_values(call.values, 0, None)
    return _ask(database, sqltext.convert_colons(text, tokens), created, findings, call, returns, setup)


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
    call: Optional[Call] = None, returns: Optional[ResultType] = None, setup: AppSetup = NO_SETUP,
) -> tuple[QueryResult, int]:  # fmt: skip
    line = call.line if call else 1
    try:
        query.sql.encode()
    except UnicodeEncodeError:
        return unchecked("unusable-text", "the text has characters that cannot be sent to a database"), line
    if "\0" in query.sql:
        return unchecked("unusable-text", "the text has a zero character, which PostgreSQL does not accept"), line

    answer = Answer()
    row = None
    for row, types in _types(query, call, findings):
        current = database.check(query, created, types)
        if current.problem or not (answer.notes or answer.helper_notes):
            answer = current
        if current.problem:
            break
    # The helpers always use a normal cursor.
    client_cursor = setup.client_cursor if call and call.style == "psycopg" else None
    problem = answer.problem
    if problem and client_cursor and problem.depends_on_cursor and problem.finding.level == "error":
        problem = replace(problem, finding=_depends_on_cursor(problem.finding, client_cursor))
    if problem is not None:
        if row:
            problem = replace(problem, finding=replace(problem.finding, message=f"{problem.finding.message} (row {row})"))
        if call and call.text and problem.position is not None and call.text.lines:
            line = call.text.lines[min(problem.position, len(call.text.lines) - 1)]
        if problem.finding.level == "unchecked" and not any(f.level == "error" for f in findings):
            return QueryResult("unchecked", (problem.finding,)), line
        findings = [problem.finding, *findings]
    mistakes = _result_mistakes(call, answer.columns)
    if returns and answer.columns and not mistakes:
        mistakes = _compare_returns(returns, database.result_columns(query, answer), call is not None and call.helper == "fetch_one", setup)
    findings = [*findings, *mistakes, *_missing_where(query.sql)]
    for note in answer.notes:
        fails_for_none = note.code == "fails-for-none"
        findings.append(_depends_on_cursor(note, client_cursor) if client_cursor and fails_for_none else note)
    if call and call.style == "helper":
        findings += answer.helper_notes
    return checked(findings), line


def _depends_on_cursor(finding: Finding, place: str) -> Finding:
    message = f"{finding.message}. This may still be right, because your code uses ClientCursor ({place})"
    return Finding("depends-on-cursor", "unchecked", message)


def _types(
    query: Converted, call: Optional[Call], findings: Sequence[Finding]
) -> list[tuple[Optional[int], Optional[list[Optional[PyType]]]]]:
    """The value types to check, one entry for each row in the call. Rows with the same types appear once."""
    rows: dict[str, tuple[Optional[int], Optional[list[Optional[PyType]]]]] = {}
    if call and call.style in ("psycopg", "helper") and not findings:
        for values in call.values:
            types: list[Optional[PyType]]
            if values.names is not None:
                types = [values.named_types.get(name) for name in query.names or ()]
            else:
                types = list(values.types) or [None] * len(query.written)
            rows.setdefault(repr(types), (values.row, types))
    return list(rows.values()) or [(None, None)]


def _result_mistakes(call: Optional[Call], columns: Optional[Sequence[str]]) -> list[Finding]:
    """What the helpers would refuse only after the statement has run."""
    if call is None or call.helper not in ("fetch_one", "fetch_all") or columns is None:
        return []
    if not columns:
        message = "this statement returns no rows. Add RETURNING, or use execute"
        return [Finding("returns-no-rows", "error", message)]
    repeated = sqltext.first_repeated(columns)
    return [Finding("duplicate-column", "error", sqltext.SAME_NAME.format(repeated))] if repeated else []


_ALSO_FITS = {("int", "float"), ("bool", "int"), ("bool", "float"), ("datetime", "date")}


def _compare_returns(returns: ResultType, columns: Sequence[ResultColumn], only_one: bool, setup: AppSetup) -> list[Finding]:
    """Compare what the query gives with what ``returns=`` declares."""
    if returns.kind == "wrong":
        message = f"returns={returns.name} does not work. Use a dataclass, or a single type such as int or str"
        return [Finding("bad-returns", "error", message)]
    if returns.kind == "not-visible":
        message = f"returns={returns.name} was not compared with the query, because it cannot be read completely here"
        return [Finding("returns-not-visible", "unchecked", message)]
    if returns.kind == "single":
        if len(columns) != 1:
            message = f"returns={returns.name} needs one column, but the query gives {len(columns)}"
            return [Finding("result-columns-mismatch", "error", message)]
        # fetch_one already says that it may give None.
        return _compare_column(replace(returns.hint, allows_none=only_one), columns[0], f"returns={returns.name}", f"returns= expects {returns.hint}", setup)

    fields = dict(returns.fields)
    names = [c.name for c in columns]
    problem = sqltext.columns_mismatch(returns.name, names, fields, [f for f in fields if f not in returns.optional_fields])
    findings = [Finding("result-columns-mismatch", "error", problem)] if problem else []
    for column in columns:
        if column.name in fields:
            place = f"{returns.name}.{column.name}"
            findings += _compare_column(fields[column.name], column, place, f"{place} is {fields[column.name]}", setup)
    return findings


def _compare_column(hint: Hint, column: ResultColumn, place: str, expected: str, setup: AppSetup) -> list[Finding]:
    """``place`` and ``expected``: how messages name the declared type, and what they say about it."""
    if hint.anything:
        return []
    findings = []
    shown = f'column "{column.name}"'
    if hint.name is None and not hint.is_list:
        message = f"the type of {place} was not compared, because it is not a type sqlvouch knows"
        return [Finding("type-unchecked", "unchecked", message)]
    loader = setup.loader_for(column.type_name)
    if loader:
        message = f"{shown} was not compared with {place}, because your code changes how psycopg reads {column.type_name} (register_loader, {loader})"  # fmt: skip
        findings.append(Finding("type-unchecked", "unchecked", message))
    elif column.arrives is None:
        message = f"{shown} has the type {column.type_name}, which sqlvouch does not compare with {place}"
        findings.append(Finding("type-unchecked", "unchecked", message))
    elif hint.is_list != column.is_list or (
        hint.name not in (None, "object", column.arrives) and (column.arrives, hint.name) not in _ALSO_FITS
    ):
        arrives = f"list[{column.arrives}]" if column.is_list else column.arrives
        message = f"{shown} arrives as {arrives} ({column.type_name}), but {expected}"
        findings.append(Finding("result-type-mismatch", "error", message))
    elif hint.is_list and hint.name != "object":
        message = f"PostgreSQL does not say whether the lists in {shown} hold empty values or other lists"
        findings.append(Finding("type-unchecked", "unchecked", message))
    if not hint.allows_none:
        if column.emptiness == "can":
            message = f"{shown} can be empty, but {place} does not allow None"
            findings.append(Finding("result-can-be-empty", "error", message))
        elif column.emptiness == "unknown":
            message = f"sqlvouch cannot tell whether {shown} can be empty, and {place} does not allow None"
            findings.append(Finding("emptiness-unknown", "unchecked", message))
    return findings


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
