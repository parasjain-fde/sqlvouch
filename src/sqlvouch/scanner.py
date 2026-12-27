"""Find database calls in Python source with ``ast``. The code is never imported or run."""

from __future__ import annotations

import ast
import io
import re
import tokenize
import warnings
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional, Union

from sqlvouch import sqltext

METHODS = {"execute", "executemany", "fetch", "fetchrow", "fetchval"}
ASYNCPG_ONLY = {"fetch", "fetchrow", "fetchval"}
HELPERS = {"fetch_one", "fetch_all", "execute"}

KNOWN_DRIVERS = {"psycopg", "psycopg_pool", "asyncpg", "sqlvouch"}
OTHER_DRIVERS = {
    "psycopg2", "psycopg2cffi", "pg8000", "aiopg", "sqlite3", "aiosqlite", "MySQLdb", "pymysql", "mysql", "aiomysql",
    "asyncmy", "mariadb", "pyodbc", "aioodbc", "pymssql", "oracledb", "cx_Oracle", "duckdb", "snowflake", "sqlalchemy",
    "sqlmodel", "django", "peewee",
}  # fmt: skip

_IGNORE = re.compile(r"#\s*sqlvouch:\s*ignore\b")

Style = Literal["psycopg", "asyncpg", "unknown"]


class UnreadableFile(Exception):
    def __init__(self, reason: str, line: int = 1) -> None:
        super().__init__(reason)
        self.line = line


@dataclass(frozen=True)
class Text:
    """Plain text from the source, with the source line of each character."""

    value: str
    lines: Sequence[int]


@dataclass(frozen=True)
class Values:
    """The values visible in a call.

    ``count``: how many are passed by position. ``names``: the names passed. Both ``None``: not visible.
    """

    count: Optional[int] = None
    names: Optional[frozenset[str]] = None
    row: Optional[int] = None
    """For ``executemany``: which row this is, starting at 1."""


NONE_PASSED: tuple[Values, ...] = ()
HIDDEN = Values()


@dataclass(frozen=True)
class Call:
    """One database call worth reporting."""

    line: int
    style: Style
    text: Optional[Text]
    """``None`` if the query is built while the program runs."""
    kind: sqltext.TextKind
    values: tuple[Values, ...]
    ignored: bool
    other_file_name: Optional[str] = None
    """Set if the query is imported from another file: how this call refers to it."""


@dataclass
class FileScan:
    calls: list[Call] = field(default_factory=list)
    skipped_calls: int = 0


@dataclass
class _Scope:
    parent: Optional[_Scope]
    is_class: bool = False
    names: dict[str, list[Optional[ast.AST]]] = field(default_factory=dict)
    """Each time a name gets a value. ``None``: cannot be followed. ``ast.alias``: imported."""
    outer_names: set[str] = field(default_factory=set)

    def bind(self, name: str, value: Optional[ast.AST]) -> None:
        if name in self.outer_names:  # global or nonlocal: it changes somewhere else
            scope = self.parent
            while scope is not None:
                scope.names.setdefault(name, []).append(None)
                scope = scope.parent
        else:
            self.names.setdefault(name, []).append(value)

    def find(self, name: str) -> tuple[Optional[ast.AST], Optional[_Scope]]:
        scope: Optional[_Scope] = self
        while scope is not None:
            if name in scope.names and (scope is self or not scope.is_class):
                values = scope.names[name]
                return (values[0], scope) if len(values) == 1 else (None, None)
            scope = scope.parent
        return None, None

    def knows(self, name: str) -> bool:
        return name in self.names or (self.parent is not None and self.parent.knows(name))


def scan_file(path: Path) -> FileScan:
    try:
        with tokenize.open(path) as file:
            source = file.read()
    except (OSError, SyntaxError, UnicodeError) as error:
        reason = "it is not valid UTF-8 text" if isinstance(error, UnicodeError) else str(error)
        raise UnreadableFile(reason) from None
    return scan_source(source)


def scan_source(source: str) -> FileScan:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # such as odd backslashes in the user's strings
            tree = ast.parse(source)
            return _Scanner(source, tree).scan()
    except SyntaxError as error:
        raise UnreadableFile(f"it is not valid Python ({error.msg})", error.lineno or 1) from None
    except (ValueError, RecursionError, MemoryError) as error:
        raise UnreadableFile(f"Python cannot read it ({type(error).__name__})") from None


class _Scanner:
    def __init__(self, source: str, tree: ast.Module) -> None:
        self.tree = tree
        self.source_lines = source.split("\n")
        self.strings: dict[int, list[tokenize.TokenInfo]] = {}
        self.ignore_lines: set[int] = set()
        self._read_tokens(source)
        self.imports: set[str] = set()
        self.helper_names: set[str] = set()
        self.found: list[tuple[ast.Call, _Scope]] = []

    def _read_tokens(self, source: str) -> None:
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type == tokenize.STRING:
                    self.strings.setdefault(token.start[0], []).append(token)
                elif token.type == tokenize.COMMENT and _IGNORE.search(token.string):
                    self.ignore_lines.add(token.start[0])
        except (tokenize.TokenError, SyntaxError):
            pass  # ast could read the file; only exact line numbers and comments are lost

    def scan(self) -> FileScan:
        self._visit(self.tree, _Scope(None))
        result = FileScan()
        for node, scope in self.found:
            call = self._read_call(node, scope)
            if call is None:
                result.skipped_calls += 1
            else:
                result.calls.append(call)
        result.calls.sort(key=lambda c: c.line)
        return result

    # --- walking the code: which names get which values ---

    def _visit(self, node: ast.AST, scope: _Scope) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            inner = _Scope(scope)
            if not isinstance(node, ast.Lambda):
                scope.bind(node.name, None)
                self._visit_all(node.decorator_list, scope)
            arguments = node.args
            self._visit_all([*arguments.defaults, *[d for d in arguments.kw_defaults if d]], scope)
            for argument in ast.walk(arguments):
                if isinstance(argument, ast.arg):
                    inner.bind(argument.arg, None)
            self._visit_all([node.body] if isinstance(node, ast.Lambda) else node.body, inner)
        elif isinstance(node, ast.ClassDef):
            scope.bind(node.name, None)
            self._visit_all([*node.decorator_list, *node.bases, *node.keywords], scope)
            self._visit_all(node.body, _Scope(scope, is_class=True))
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            self._visit_all(ast.iter_child_nodes(node), _Scope(scope))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    if node.value is not None:
                        scope.bind(target.id, node.value)
                else:
                    self._visit(target, scope)
            if node.value is not None:
                self._visit(node.value, scope)
        else:
            self._visit_other(node, scope)

    def _visit_other(self, node: ast.AST, scope: _Scope) -> None:
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            scope.outer_names.update(node.names)
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            scope.bind(node.id, None)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            scope.bind(node.name, None)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            self._read_import(node, scope)
        elif type(node).__name__ in ("MatchAs", "MatchStar", "MatchMapping"):  # newer than Python 3.9
            captured = getattr(node, "name", None) or getattr(node, "rest", None)
            if captured:
                scope.bind(captured, None)
        elif isinstance(node, ast.Call):
            if self._is_helper(node.func):
                raise NotImplementedError("calls to the sqlvouch helpers are checked from step 3")
            if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS:
                self.found.append((node, scope))
        self._visit_all(ast.iter_child_nodes(node), scope)

    def _visit_all(self, nodes: Union[Sequence[ast.AST], Iterator[ast.AST]], scope: _Scope) -> None:
        for node in nodes:
            self._visit(node, scope)

    def _read_import(self, node: Union[ast.Import, ast.ImportFrom], scope: _Scope) -> None:
        for alias in node.names:
            scope.bind(alias.asname or alias.name.split(".")[0], alias)
            if isinstance(node, ast.Import):
                self.imports.add(alias.name.split(".")[0])
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            self.imports.add(node.module.split(".")[0])
            if node.module == "sqlvouch":
                self.helper_names.update(a.asname or a.name for a in node.names if a.name in HELPERS)

    def _is_helper(self, function: ast.expr) -> bool:
        if isinstance(function, ast.Name):
            return function.id in self.helper_names
        return (
            isinstance(function, ast.Attribute)
            and function.attr in HELPERS
            and isinstance(function.value, ast.Name)
            and function.value.id == "sqlvouch"
            and "sqlvouch" in self.imports
        )

    # --- reading one call ---

    def _read_call(self, node: ast.Call, scope: _Scope) -> Optional[Call]:
        """``None`` if the call does not look like it has anything to do with SQL."""
        near_database = bool(self.imports & (KNOWN_DRIVERS | OTHER_DRIVERS))
        query = node.args[0] if node.args else _keyword(node, "query", "sql", "command")
        if query is None:
            return None
        text = self._text(query, scope)
        kind: sqltext.TextKind = "rows"
        if text is None:
            start = self._visible_start(query, scope)
            looks_like_sql = start is not None and sqltext.classify(sqltext.tokenize(start), False) != "not-sql"
            if not near_database and not looks_like_sql:
                return None
        else:
            kind = sqltext.classify(sqltext.tokenize(text.value), near_database)
            if kind == "not-sql":
                return None
        style = self._style(node, text)
        lines = {*range(node.lineno, (node.end_lineno or node.lineno) + 1), *(text.lines if text else ())}
        return Call(
            line=node.lineno,
            style=style,
            text=text,
            kind=kind,
            values=self._values(node, style, text),
            ignored=bool(lines & self.ignore_lines),
            other_file_name=self._other_file_name(query, scope) if text is None else None,
        )

    def _style(self, node: ast.Call, text: Optional[Text]) -> Style:
        assert isinstance(node.func, ast.Attribute)
        has_dollar = text is not None and sqltext.highest_dollar(sqltext.tokenize(text.value)) > 0
        asyncpg = "asyncpg" in self.imports
        if asyncpg and (node.func.attr in ASYNCPG_ONLY or has_dollar):
            return "asyncpg"
        if self.imports & OTHER_DRIVERS:
            return "unknown"
        if "psycopg" in self.imports or "psycopg_pool" in self.imports:
            return "psycopg"
        return "asyncpg" if asyncpg or node.func.attr in ASYNCPG_ONLY or has_dollar else "psycopg"

    def _text(self, node: ast.AST, scope: _Scope, depth: int = 0) -> Optional[Text]:
        """The plain text of an expression, or ``None`` if it is only known while the program runs."""
        if depth > 20:  # such as a = b; b = a
            return None
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bytes):
                value = node.value.decode("utf-8", "replace")
                return Text(value, [node.lineno] * len(value))
            return Text(node.value, self._lines(node, node.value)) if isinstance(node.value, str) else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self._text(node.left, scope, depth + 1), self._text(node.right, scope, depth + 1)
            return Text(left.value + right.value, [*left.lines, *right.lines]) if left and right else None
        if isinstance(node, ast.JoinedStr) and all(isinstance(v, ast.Constant) for v in node.values):
            value = "".join(str(v.value) for v in node.values if isinstance(v, ast.Constant))
            return Text(value, [node.lineno] * len(value))
        if isinstance(node, ast.Name):
            found, found_in = scope.find(node.id)
            return self._text(found, found_in, depth + 1) if found is not None and found_in is not None else None
        return None

    def _lines(self, node: ast.Constant, value: str) -> list[int]:
        """The source line of each character. Falls back to the first line if it cannot be worked out."""
        try:
            lines = self._exact_lines(node, value)
        except (IndexError, ValueError, SyntaxError):  # odd positions inside f-strings before Python 3.12
            lines = None
        return lines or [node.lineno] * len(value)

    def _exact_lines(self, node: ast.Constant, value: str) -> Optional[list[int]]:
        start = (node.lineno, self._column(node.lineno, node.col_offset))
        end_line = node.end_lineno or node.lineno
        end = (end_line, self._column(end_line, node.end_col_offset or 0))
        parts = [
            token
            for line in range(node.lineno, end_line + 1)
            for token in self.strings.get(line, [])
            if token.start >= start and token.end <= end
        ]
        text = ""
        lines: list[int] = []
        for token in parts:
            part = ast.literal_eval(token.string)
            if not isinstance(part, str):
                break
            line = token.start[0]
            for character in part:
                lines.append(line)
                if character == "\n" and "\\" not in token.string:
                    line += 1
            text += part
        return lines if text == value else None

    def _column(self, line: int, utf8_offset: int) -> int:
        return len(self.source_lines[line - 1].encode()[:utf8_offset].decode("utf-8", "ignore"))

    def _visible_start(self, node: Optional[ast.AST], scope: Optional[_Scope], depth: int = 0) -> Optional[str]:
        """The first plain text in an expression such as ``f"SELECT {x}"`` or ``SQL("SELECT").format(x)``."""
        if node is None or scope is None or depth > 20:
            return None
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.JoinedStr):
            return self._visible_start(node.values[0], scope, depth + 1) if node.values else None
        if isinstance(node, ast.BinOp):
            return self._visible_start(node.left, scope, depth + 1)
        if isinstance(node, ast.IfExp):
            return self._visible_start(node.body, scope, depth + 1)
        if isinstance(node, ast.Name):
            return self._visible_start(*scope.find(node.id), depth + 1)
        if isinstance(node, ast.Attribute):
            return self._visible_start(node.value, scope, depth + 1)
        if isinstance(node, ast.Call):
            in_function = self._visible_start(node.func, scope, depth + 1)
            return in_function or (self._visible_start(node.args[0], scope, depth + 1) if node.args else None)
        return None

    def _other_file_name(self, node: ast.expr, scope: _Scope) -> Optional[str]:
        """How the code writes the query, such as ``queries.GET_USER``, if it is imported."""
        found: Optional[ast.AST] = node
        found_in: Optional[_Scope] = scope
        for _ in range(20):
            while isinstance(found, ast.Attribute):
                found = found.value
            if not isinstance(found, ast.Name) or found_in is None:
                return None
            if not found_in.knows(found.id):
                return ast.unparse(node) if found_in.knows("*") else None
            found, found_in = found_in.find(found.id)
            if isinstance(found, ast.alias):
                return ast.unparse(node)
        return None

    # --- the values passed with the query ---

    def _values(self, node: ast.Call, style: Style, text: Optional[Text]) -> tuple[Values, ...]:
        assert isinstance(node.func, ast.Attribute)
        many = node.func.attr == "executemany"
        rest = node.args[1:]
        if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
            return (HIDDEN,)
        if style == "asyncpg" and not many:
            return (Values(count=len(rest)),) if rest else NONE_PASSED
        passed = rest[0] if rest else _keyword(node, "params_seq", "params", "args")
        if passed is None or (isinstance(passed, ast.Constant) and passed.value is None):
            return NONE_PASSED
        if not many:
            return (_read_values(passed),)
        if isinstance(passed, (ast.List, ast.Tuple)):
            rows = [_read_values(row) for row in passed.elts]
            return tuple(Values(r.count, r.names, i) for i, r in enumerate(rows, 1)) or (HIDDEN,)
        if isinstance(passed, (ast.ListComp, ast.GeneratorExp)):
            return (_read_values(passed.elt),)
        return (HIDDEN,)


def _read_values(node: ast.expr) -> Values:
    if isinstance(node, (ast.Tuple, ast.List)):
        return HIDDEN if any(isinstance(e, ast.Starred) for e in node.elts) else Values(count=len(node.elts))
    if isinstance(node, ast.Dict):
        names = [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        return Values(names=frozenset(names)) if len(names) == len(node.keys) else HIDDEN
    return HIDDEN


def _keyword(node: ast.Call, *names: str) -> Optional[ast.expr]:
    return next((k.value for k in node.keywords if k.arg in names), None)
