"""Everything that is specific to PostgreSQL. Other databases will get their own module."""

from __future__ import annotations

import os
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from difflib import get_close_matches
from itertools import islice, product
from typing import Any, Optional, Union

import psycopg
from psycopg import pq
from psycopg.conninfo import conninfo_to_dict

from sqlvouch.emptiness import Emptiness, EmptinessCheck
from sqlvouch.results import Finding, Level, SetupError
from sqlvouch.sqltext import Converted, Token, name_at, names_in, tokenize
from sqlvouch.valuetypes import PyType

LOCK_TIMEOUT_MS = 5_000
STATEMENT_TIMEOUT_MS = 15_000
CONNECT_TIMEOUT_S = 10

ADDRESS_HELP = "It should look like postgresql://user@localhost/app."

_CODES = {"42601": "syntax-error", "42702": "ambiguous-column"}
# PostgreSQL says these when it cannot match types. Without the values, that may be a false alarm.
_TYPE_ERRORS = {"42P18", "42P08", "42725", "42804", "42883"}
# The same value written twice counts as two different ones here, but not when it is part of the text.
_GROUPING_ERRORS = {"42803", "42P10"}

# PostgreSQL's fixed numbers for its own types: (one value, a list of them).
_INT2, _INT4, _INT8, _NUMERIC, _FLOAT8 = (21, 1005), (23, 1007), (20, 1016), (1700, 1231), (701, 1022)
_DATE, _TIMESTAMP, _TIMESTAMPTZ = (1082, 1182), (1114, 1115), (1184, 1185)
_INTS = [_INT4, _INT2, _INT8, _NUMERIC]
# What psycopg 3 may send for each Python type. It picks the size of an int from the value.
# A float hint also accepts an int, and a date hint also accepts a datetime. Text is sent without a type.
_SENT = {
    "int": _INTS,
    "float": [_FLOAT8, *_INTS],
    "bool": [(16, 1000)],
    "bytes": [(17, 1001)],
    "Decimal": [_NUMERIC],
    "date": [_DATE, _TIMESTAMP, _TIMESTAMPTZ],
    "datetime": [_TIMESTAMP, _TIMESTAMPTZ],
    "time": [(1083, 1183), (1266, 1270)],
    "timedelta": [(1186, 1187)],
    "UUID": [(2950, 2951)],
}
_SQL_NAMES = {
    "str": "text", "float": "float8", "bool": "boolean", "bytes": "bytea", "Decimal": "numeric",
    "datetime": "timestamptz", "timedelta": "interval", "UUID": "uuid", "None": "text", "dict": "jsonb",
}  # fmt: skip
_WHOLE_NUMBERS = {21, 23, 20, 1005, 1007, 1016}
_NUMBERS = _WHOLE_NUMBERS | {700, 701, 1700, 1021, 1022, 1231}
_TEXTS = {25, 1043, 1042, 19, 18}
_TEXT_LISTS = {1009, 1015, 1014, 1003}
_FIRST_CUSTOM_TYPE = 16384
# Types a hidden value might have, to find out whether knowing it would help.
_GUESSES = [20, 1700, 701, 25, 16, 1082, 1114, 1184, 1083, 1186, 2950, 3802, 17, 1016, 1009]
_MOST_TRIES = 64

# What psycopg 3 makes of PostgreSQL's own types, and which type a list type holds.
_ARRIVES = {
    16: "bool", 17: "bytes", 21: "int", 23: "int", 20: "int", 26: "int", 700: "float", 701: "float", 1700: "Decimal",
    25: "str", 1043: "str", 1042: "str", 19: "str", 1082: "date", 1114: "datetime", 1184: "datetime", 1083: "time",
    1266: "time", 1186: "timedelta", 2950: "UUID",
}  # fmt: skip
_ITEMS = {
    1000: 16, 1001: 17, 1005: 21, 1007: 23, 1016: 20, 1028: 26, 1021: 700, 1022: 701, 1231: 1700, 1009: 25, 1015: 1043,
    1014: 1042, 1003: 19, 1182: 1082, 1115: 1114, 1185: 1184, 1183: 1083, 1270: 1266, 1187: 1186, 2951: 2950,
}  # fmt: skip


@dataclass(frozen=True)
class Problem:
    """What PostgreSQL said about one query, and where in the original text."""

    finding: Finding
    position: Optional[int] = None
    depends_on_cursor: bool = False
    """The query may still be right if the values are put into its text, as ClientCursor does."""


@dataclass(frozen=True)
class Answer:
    """What PostgreSQL said about one query and one set of value types."""

    problem: Optional[Problem] = None
    notes: tuple[Finding, ...] = ()
    """Smaller things about the values, when the query itself is right."""
    helper_notes: tuple[Finding, ...] = ()
    """More of them, only worth showing for the helpers. Plain calls often show no types at all."""
    columns: Optional[tuple[str, ...]] = None
    """The names of the result columns. ``None`` if the query is wrong."""
    prepared: Optional[_Prepared] = None


@dataclass(frozen=True)
class ResultColumn:
    name: str
    arrives: Optional[str]
    """The Python type psycopg makes of it. ``None`` if not known, as for JSON and enums."""
    is_list: bool
    type_name: str
    emptiness: Emptiness


@dataclass(frozen=True)
class _Prepared:
    types: tuple[int, ...]
    """The type PostgreSQL chose for each value."""
    columns: tuple[str, ...]
    sources: tuple[tuple[int, int, int], ...]
    """For each column: its type, and the table and column number it comes from, or 0."""


@dataclass(frozen=True)
class _ServerError:
    state: str
    message: str
    position: Optional[int]
    source: str


class Postgres:
    """A connection that only ever prepares queries. It never runs them."""

    def __init__(self, address: str) -> None:
        try:
            settings = conninfo_to_dict(address)
        except psycopg.Error:
            # The driver's message can repeat the address, so it is not shown.
            extra = " Remove the part after the + sign." if "+" in address.split("://")[0] else ""
            raise SetupError(f"The database address is not valid. {ADDRESS_HELP}{extra}") from None
        options: dict[str, Any] = {"client_encoding": "utf8", "application_name": "sqlvouch"}
        if "connect_timeout" not in settings:
            options["connect_timeout"] = CONNECT_TIMEOUT_S
        problem = None
        try:
            self._conn = psycopg.connect(address, autocommit=True, prepare_threshold=None, **options)
        except (psycopg.Error, UnicodeError) as error:
            problem = _without_password(str(error), settings)
        if problem is not None:  # raised here, so the driver's error is not attached to ours
            raise SetupError(f"Could not connect to the database. {problem}")
        self._last_sql: Optional[str] = None
        self._remembered: dict[str, list[tuple[Any, ...]]] = {}
        self._answers: dict[tuple[int, ...], Union[_Prepared, _ServerError]] = {}
        version = self._conn.info.server_version
        self.description = f'PostgreSQL {version // 10000}.{version % 10000}, database "{self._conn.info.dbname}"'

    def close(self) -> None:
        self._conn.close()

    def check(
        self, query: Converted, created: Collection[str], types: Optional[Sequence[Optional[PyType]]] = None
    ) -> Answer:
        """Ask PostgreSQL to prepare the query.

        ``created``: names that the project's own SQL creates.
        ``types``: the Python type of each value, ``None`` for a type that is not visible.
        """
        try:
            return _TypeCheck(self, query, created, types or ()).run()
        except psycopg.OperationalError:
            raise SetupError("The connection to the database was lost.") from None

    def result_columns(self, query: Converted, answer: Answer) -> list[ResultColumn]:
        """What each result column holds. ``answer``: from ``check``, for a query that is right."""
        if answer.prepared is None:
            return []
        try:
            check = EmptinessCheck(tokenize(query.sql), self._remember)
            columns = []
            for i, (type_number, table, number) in enumerate(answer.prepared.sources):
                arrives = _ARRIVES.get(type_number) or _ARRIVES.get(_ITEMS.get(type_number, 0))
                emptiness = check.column(i, len(answer.prepared.sources), table, number)
                columns.append(
                    ResultColumn(
                        answer.prepared.columns[i], arrives, type_number in _ITEMS, self.type_name(type_number), emptiness
                    )
                )
            return columns
        except psycopg.OperationalError:
            raise SetupError("The connection to the database was lost.") from None

    def prepare(self, sql: str, types: tuple[int, ...]) -> Union[_Prepared, _ServerError]:
        """Prepare the query with these value types. 0: let PostgreSQL choose."""
        if self._last_sql != sql:
            self._last_sql = sql
            self._answers.clear()
        if types not in self._answers:
            self._answers[types] = self._ask(sql, types)
        return self._answers[types]

    def _ask(self, sql: str, types: tuple[int, ...]) -> Union[_Prepared, _ServerError]:
        raw = self._conn.pgconn
        try:
            # A transaction of its own, so one bad query cannot affect the next.
            self._run(
                "BEGIN READ ONLY;"
                f"SET LOCAL lock_timeout = {int(LOCK_TIMEOUT_MS)};"
                f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_MS)}"
            )
            result = raw.prepare(b"", sql.encode(), types)
            if result.status == pq.ExecStatus.COMMAND_OK:
                result = raw.describe_prepared(b"")
            if result.status == pq.ExecStatus.COMMAND_OK:
                return _Prepared(
                    tuple(result.param_type(i) for i in range(result.nparams)),
                    tuple((result.fname(i) or b"").decode("utf-8", "replace") for i in range(result.nfields)),
                    tuple((result.ftype(i), result.ftable(i), result.ftablecol(i)) for i in range(result.nfields)),
                )

            def read(which: pq.DiagnosticField) -> str:
                return (result.error_field(which) or b"").decode("utf-8", "replace")

            position = read(pq.DiagnosticField.STATEMENT_POSITION)
            return _ServerError(
                read(pq.DiagnosticField.SQLSTATE),
                read(pq.DiagnosticField.MESSAGE_PRIMARY),
                int(position) - 1 if position else None,
                read(pq.DiagnosticField.SOURCE_FUNCTION),
            )
        finally:
            self._run("ROLLBACK")

    def _run(self, command: str) -> None:
        result = self._conn.pgconn.exec_(command.encode())
        if result.status != pq.ExecStatus.COMMAND_OK:
            raise psycopg.OperationalError("connection lost")

    # --- turning PostgreSQL's answer into a finding ---

    def explain(self, error: _ServerError, query: Converted, created: Collection[str]) -> Problem:
        tokens = tokenize(query.sql)
        name = name_at(tokens, error.position) if error.position is not None else ()
        if name and name[-1] not in error.message:
            name = ()  # the error is about something else near this place, so use PostgreSQL's own words
        code, level, message = self._describe(error, name, tokens, query, created)
        position = None if error.position is None else query.original_position(error.position)
        in_place_of_value = code == "syntax-error" and error.message.endswith(f'at or near "{_value_at(tokens, error)}"')
        depends = bool(query.written) and (
            code in ("unknown-value-type", "wrong-types")
            or error.state in _GROUPING_ERRORS
            or (in_place_of_value and not _in_list_hint(tokens, error.position or 0, query.written))
        )
        return Problem(Finding(code, level, message), position, depends)

    def _describe(
        self, error: _ServerError, name: tuple[str, ...], tokens: Sequence[Token], query: Converted,
        created: Collection[str],
    ) -> tuple[str, Level, str]:  # fmt: skip
        state = error.state
        message = error.message
        for number, written in enumerate(query.written, 1):
            message = message.replace(f'"${number}"', f'"{written}"')

        if state == "55P03":
            return "table-locked", "unchecked", "a table is locked by someone else, so this was not checked"
        if state == "57014":
            return "database-too-slow", "unchecked", "the database took too long to answer"
        if state == "42501":
            return "no-permission", "unchecked", f"this database user may not look at it: {message}"
        if state == "42P01" and name and error.source == "parserOpenTable":
            return self._unknown_table(name, created)
        if state == "42P01":
            return "unknown-table", "error", message
        if state == "42703" and name:
            return self._unknown_column(name[-1], tokens, created)
        if state == "42703":
            return "unknown-column", "error", message
        if state == "42883" and name:
            answer = self._unknown_function(name, created)
            if answer:
                return answer
        if state in _TYPE_ERRORS:
            if query.written or any(t.kind == "dollar" for t in tokens):
                return "unknown-value-type", "unchecked", f"this depends on the types of the values: {message}"
            return "wrong-types", "error", message
        if state == "42601" and error.position is not None:
            hint = _in_list_hint(tokens, error.position, query.written)
            if hint:
                return "syntax-error", "error", hint
        if state in _CODES:
            return _CODES[state], "error", message
        if state[:2] in ("42", "22", "3F", "0A"):
            return "invalid-query", "error", message
        return "database-problem", "unchecked", f"the database could not check this: {message}"

    def _unknown_table(self, name: tuple[str, ...], created: Collection[str]) -> tuple[str, Level, str]:
        shown = ".".join(name)
        if name[-1] in created:
            return "created-by-project", "unchecked", f'table "{shown}" is created by your own code, so it is not in this database yet'  # fmt: skip
        if len(name) == 1:
            schemas = self._column(
                """SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                   WHERE c.relname = %s AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname !~ '^pg_' ORDER BY 1""",
                (name[0],),
            )
            if schemas:
                return "other-schema", "unchecked", _in_other_schema("table", name[0], schemas)
            known = self._column(
                "SELECT relname FROM pg_class WHERE relkind IN ('r', 'p', 'v', 'm', 'f') AND pg_table_is_visible(oid)"
                " AND relnamespace <> 'pg_catalog'::regnamespace",
                (),
            )
        else:
            known = [
                f"{name[-2]}.{table}"
                for table in self._column(
                    """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm', 'f')""",
                    (name[-2],),
                )
            ]
        return "unknown-table", "error", f'table "{shown}" does not exist{_did_you_mean(shown, known)}'

    def _unknown_column(
        self, name: str, tokens: Sequence[Token], created: Collection[str]
    ) -> tuple[str, Level, str]:
        used = names_in(tokens)
        for table in used:
            if table[-1] in created:
                return "created-by-project", "unchecked", f'column "{name}" may belong to "{table[-1]}", which your own code creates'  # fmt: skip
        columns = self._column(
            """SELECT DISTINCT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE a.attnum > 0 AND NOT a.attisdropped AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                 AND ((pg_table_is_visible(c.oid) AND c.relname = ANY(%s)) OR n.nspname || '.' || c.relname = ANY(%s))
               ORDER BY 1""",
            ([t[0] for t in used if len(t) == 1], [".".join(t[:2]) for t in used if len(t) > 1]),
        )
        return "unknown-column", "error", f'column "{name}" does not exist{_did_you_mean(name, columns)}'

    def _unknown_function(self, name: tuple[str, ...], created: Collection[str]) -> Optional[tuple[str, Level, str]]:
        """``None`` if the function exists, so the problem is the types of its arguments."""
        shown = ".".join(name)
        if name[-1] in created:
            return "created-by-project", "unchecked", f'function "{shown}" is created by your own code'
        rows = self._conn.execute(
            """SELECT n.nspname, pg_function_is_visible(p.oid) FROM pg_proc p
               JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.proname = %s""",
            (name[-1],),
        ).fetchall()
        if len(name) > 1:
            rows = [(schema, True) for schema, _ in rows if schema == name[-2]]
        if any(visible for _, visible in rows):
            return None
        if rows:
            return "other-schema", "unchecked", _in_other_schema("function", name[-1], sorted({r[0] for r in rows}))
        return "unknown-function", "error", f'function "{shown}" does not exist'

    def _remember(self, query: str, values: tuple[object, ...]) -> list[tuple[Any, ...]]:
        """Ask the catalogue. Every answer is kept, because many queries in a project use the same tables."""
        key = query + repr(values)
        if key not in self._remembered:
            self._remembered[key] = self._conn.execute(query.encode(), values).fetchall()
        return self._remembered[key]

    def type_name(self, number: int) -> str:
        return str(self._remember("SELECT format_type(%s::oid, NULL)", (number,))[0][0])

    def _column(self, query: str, values: tuple[object, ...]) -> list[str]:
        return [row[0] for row in self._conn.execute(query.encode(), values)]


class _TypeCheck:
    """Prepare one query with the types psycopg would send, and explain what does not fit."""

    def __init__(
        self, database: Postgres, query: Converted, created: Collection[str], types: Sequence[Optional[PyType]]
    ) -> None:
        self.database = database
        self.query = query
        self.created = created
        self.types = types
        self.options = [_options(t) for t in types]
        # A dict counts as hidden: psycopg only sends it if the app has told it how.
        self.hidden = [i for i, t in enumerate(types) if t is None or t.name == "dict"]

    def run(self) -> Answer:
        first = self._try([o[0] for o in self.options])
        problem = None
        if isinstance(first, _ServerError):
            problem = self.database.explain(first, self.query, self.created)
            if len(self.hidden) == len(self.types):  # no visible types, so there is nothing more to learn
                return Answer(problem)
            # If the query is fine without the types, the types are the problem, whatever PostgreSQL calls it.
            fine_without = isinstance(self._try([0] * len(self.types)), _Prepared)
            if not fine_without and problem.finding.code != "unknown-value-type":
                return Answer(problem)
            message = f"this depends on the types of the values: {first.message}"
            problem = Problem(Finding("unknown-value-type", "unchecked", message), problem.position, True)
        found, complete = self._first_that_works(self.options)
        if found is None:
            assert isinstance(first, _ServerError)
            if not complete or self._could_be_right():
                return Answer(problem)
            return Answer(self._what_is_wrong(first))
        chosen, prepared = found
        wrong = self._text_for_a_number(prepared)
        if wrong:
            return Answer(wrong)
        needs_jsonb, helper_notes = self._hidden_types()
        notes = (*self._fails_for_none(chosen), *needs_jsonb, *self._text_that_may_not_fit(prepared))
        return Answer(None, notes, tuple(helper_notes), prepared.columns, prepared)

    def _try(self, types: Sequence[int]) -> Union[_Prepared, _ServerError]:
        return self.database.prepare(self.query.sql, tuple(types))

    def _first_that_works(
        self, options: Sequence[Sequence[int]]
    ) -> tuple[Optional[tuple[tuple[int, ...], _Prepared]], bool]:
        """The first combination PostgreSQL accepts, and whether every combination was tried if there is none."""
        combinations = product(*options)
        for types in islice(combinations, _MOST_TRIES):
            answer = self._try(types)
            if isinstance(answer, _Prepared):
                return (types, answer), True
        return None, next(combinations, None) is None

    def _could_be_right(self) -> bool:
        """Would the query be accepted if a hidden value had the right type?"""
        for i in self.hidden:
            options = list(self.options)
            for guess in _GUESSES:
                options[i] = [guess]
                found, complete = self._first_that_works(options)
                if found or not complete:
                    return True
        return False

    def _what_is_wrong(self, error: _ServerError) -> Problem:
        untyped = self._try([0] * len(self.types))
        for i, kind in enumerate(self.types):
            if kind is None or self.options[i] == [0]:
                continue
            alone = [[0]] * i + [self.options[i]] + [[0]] * (len(self.types) - i - 1)
            if isinstance(untyped, _Prepared) and self._first_that_works(alone)[0] is None:
                needed = untyped.types[i]
                if needed >= _FIRST_CUSTOM_TYPE:
                    name = self.database.type_name(needed)
                    text = f"the type of {self._name(i)} was not checked, because {name} is a custom type"
                    return Problem(Finding("type-unchecked", "unchecked", text), self._position(i))
                wrong = self._mismatch(i, f"is {_shown(kind)}, but the query needs {self.database.type_name(needed)}")
                return replace(wrong, depends_on_cursor=True)
        if error.state == "42P18":
            for i, kind in enumerate(self.types):
                if kind and error.message.endswith(f"${i + 1}"):
                    message = f"PostgreSQL cannot tell the type of {self._name(i)}. {self._write_type(i, kind)}"
                    return Problem(Finding("unknown-value-type", "error", message), self._position(i), True)
        position = None if error.position is None else self.query.original_position(error.position)
        return Problem(Finding("type-mismatch", "error", f"the types do not fit: {error.message}"), position, True)

    def _text_for_a_number(self, prepared: _Prepared) -> Optional[Problem]:
        for i, kind in enumerate(self.types):
            needed = prepared.types[i]
            if kind is None or kind.name != "str" or needed not in _NUMBERS or self._is_cast(i):
                continue
            name = self.database.type_name(needed)
            if kind.literal is None:
                return self._mismatch(i, f"is {kind}, but the query needs {name}")
            for text in kind.literal if isinstance(kind.literal, list) else [kind.literal]:
                if not _is_number(str(text), needed in _WHOLE_NUMBERS):
                    return self._mismatch(i, f"is {text!r}, but the query needs {name}")
        return None

    def _fails_for_none(self, chosen: tuple[int, ...]) -> list[Finding]:
        findings = []
        for i, kind in enumerate(self.types):
            if kind is None or not kind.optional:
                continue
            answer = self._try([*chosen[:i], 0, *chosen[i + 1 :]])  # psycopg sends None without a type
            if isinstance(answer, _ServerError) and (answer.state == "42P18" or not self.hidden):
                message = f"this fails when {self._name(i)} is None. {self._write_type(i, kind)}"
                findings.append(Finding("fails-for-none", "warning", message))
        return findings

    def _hidden_types(self) -> tuple[list[Finding], list[Finding]]:
        """Warnings about dict values, and which types were not checked."""
        warnings, findings = [], []
        for i, kind in enumerate(self.types):
            if kind is not None and kind.name == "dict":
                fix = "[Jsonb(d) for d in ...]" if kind.is_list else "Jsonb(...)"
                message = f"{self._name(i)} is {kind}, which psycopg cannot send as it is. Use {fix} from psycopg.types.json"
                warnings.append(Finding("needs-jsonb", "warning", message))
                message = f"the type of {self._name(i)} was not checked, because it depends on how your app sends a dict"
                findings.append(Finding("type-unchecked", "unchecked", message))
        names = " and ".join(self._name(i) for i in self.hidden if self.types[i] is None)
        if names:
            message = f"the type of {names} was not checked, because the code here does not show it"
            findings.append(Finding("type-unchecked", "unchecked", message))
        return warnings, findings

    def _text_that_may_not_fit(self, prepared: _Prepared) -> list[Finding]:
        findings = []
        for i, kind in enumerate(self.types):
            needed = prepared.types[i]
            fine = _TEXT_LISTS if kind and kind.is_list else _TEXTS
            if kind is None or kind.name != "str" or needed in fine:
                continue
            if needed in _NUMBERS and kind.literal is not None:
                continue  # already compared
            message = f"{self._name(i)} is text, and only running the query shows whether it fits {self.database.type_name(needed)}"  # fmt: skip
            findings.append(Finding("type-unchecked", "unchecked", message))
        return findings

    def _name(self, i: int) -> str:
        written = self.query.written[i] if i < len(self.query.written) else f"${i + 1}"
        return f"value {i + 1}" if written in ("%s", "%b", "%t") else written

    def _write_type(self, i: int, kind: PyType) -> str:
        written = self.query.written[i] if i < len(self.query.written) else f"${i + 1}"
        return f"Write its type where it is first used: {written}::{_SQL_NAMES.get(kind.name, kind.name)}{'[]' if kind.is_list else ''}"  # fmt: skip

    def _mismatch(self, i: int, message: str) -> Problem:
        return Problem(Finding("type-mismatch", "error", f"{self._name(i)} {message}"), self._position(i))

    def _places(self, i: int) -> list[tuple[int, list[Token]]]:
        tokens = tokenize(self.query.sql)
        return [(n, tokens) for n, t in enumerate(tokens) if t.kind == "dollar" and t.text == f"${i + 1}"]

    def _position(self, i: int) -> Optional[int]:
        places = self._places(i)
        return self.query.original_position(places[0][1][places[0][0]].start) if places else None

    def _is_cast(self, i: int) -> bool:
        """``:a::int`` or ``CAST(:a AS int)``: turning text into a number is what the developer asked for."""
        for n, tokens in self._places(i):
            after = tokens[n + 1] if n + 1 < len(tokens) else None
            if after and (after.text == "::" or (after.is_word("AS") and n > 1 and tokens[n - 2].is_word("CAST"))):
                return True
        return False


def _options(kind: Optional[PyType]) -> list[int]:
    """The types psycopg may send for a value. 0: it sends no type."""
    if kind is None or kind.name not in _SENT:
        return [0]
    if type(kind.literal) is int:
        for size, numbers in ((15, _INT2), (31, _INT4), (63, _INT8)):
            if -(2**size) <= kind.literal < 2**size:
                return [numbers[0]]
        return [_NUMERIC[0]]
    if type(kind.literal) is float:
        return [_FLOAT8[0]]
    return [pair[1 if kind.is_list else 0] for pair in _SENT[kind.name]]


def _shown(kind: PyType) -> str:
    return str(kind) if kind.literal is None or kind.is_list else f"{kind.literal!r}"


def _is_number(text: str, whole: bool) -> bool:
    try:
        int(text, 0) if whole and text.strip()[:2].lower() in ("0x", "0o", "0b") else int(text) if whole else float(text)
    except ValueError:
        return False
    return True


def _value_at(tokens: Sequence[Token], error: _ServerError) -> Optional[str]:
    """The value, such as ``$1``, at the place of the error."""
    return next((t.text for t in tokens if t.kind == "dollar" and t.start == error.position), None)


def _in_list_hint(tokens: Sequence[Token], position: int, written: Sequence[str]) -> Optional[str]:
    """``IN :ids`` is a syntax error in PostgreSQL. Say what to write instead."""
    i = next((n for n, t in enumerate(tokens) if t.start == position and t.kind == "dollar"), 0)
    if i < 1 or not tokens[i - 1].is_word("IN"):
        return None
    number = int(tokens[i].text[1:])
    value = written[number - 1] if number <= len(written) else tokens[i].text
    if i > 1 and tokens[i - 2].is_word("NOT"):
        return f"NOT IN {value} does not work with a list. Write <> ALL({value})"
    return f"IN {value} does not work with a list. Write = ANY({value})"


def _in_other_schema(what: str, name: str, schemas: Sequence[str]) -> str:
    places = " and ".join(f'"{s}"' for s in schemas)
    word = "schema" if len(schemas) == 1 else "schemas"
    return (
        f'{what} "{name}" was not found under that name, but it exists in {word} {places}. '
        f"This is fine if your app sets search_path; otherwise write {schemas[0]}.{name}"
    )


def _did_you_mean(wrong: str, known: Sequence[str]) -> str:
    by_lower = {k.lower(): k for k in known}
    close = get_close_matches(wrong.lower(), by_lower, n=1, cutoff=0.7)
    if not close:
        return ""
    right = by_lower[close[0]]
    quotes = "" if right == right.lower() else " Names with capital letters need double quotes in SQL."
    return f'. Did you mean "{right}"?{quotes}'


def _without_password(message: str, settings: dict[str, Any]) -> str:
    secrets = [str(s) for s in (settings.get("password"), os.environ.get("PGPASSWORD")) if s]
    if any(s in message for s in secrets):
        return "Check the address, the user and the password."
    return " ".join(message.split())
