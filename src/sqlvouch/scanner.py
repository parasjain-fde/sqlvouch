"""Find database calls in Python source with ``ast``. The code is never imported or run."""

from __future__ import annotations

import ast
import io
import re
import tokenize
import warnings
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, Optional, Union

from sqlvouch import sqltext
from sqlvouch.scopes import Binding, Imported, Scope
from sqlvouch.valuetypes import PyType, type_of_value

METHODS = {"execute", "executemany", "fetch", "fetchrow", "fetchval"}
ASYNCPG_ONLY = {"fetch", "fetchrow", "fetchval"}
HELPERS = {"sqlvouch.fetch_one": "fetch_one", "sqlvouch.fetch_all": "fetch_all", "sqlvouch.execute": "execute"}

KNOWN_DRIVERS = {"psycopg", "psycopg_pool", "asyncpg", "sqlvouch"}
OTHER_DRIVERS = {
    "psycopg2", "psycopg2cffi", "pg8000", "aiopg", "sqlite3", "aiosqlite", "MySQLdb", "pymysql", "mysql", "aiomysql",
    "asyncmy", "mariadb", "pyodbc", "aioodbc", "pymssql", "oracledb", "cx_Oracle", "duckdb", "snowflake", "sqlalchemy",
    "sqlmodel", "django", "peewee",
}  # fmt: skip

_IGNORE = re.compile(r"#\s*sqlvouch:\s*ignore\b")

Style = Literal["psycopg", "asyncpg", "helper", "unknown"]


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
    types: tuple[Optional[PyType], ...] = ()
    """The types of values passed by position. ``None`` for a type that is not visible."""
    named_types: Mapping[str, Optional[PyType]] = field(default_factory=dict)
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
    helper: Optional[str] = None
    """Which sqlvouch helper is called, if any."""
    returns: Optional[tuple[ast.expr, Scope]] = None
    """What is passed as ``returns=``, and where its names are looked up."""
    missing_position: bool = False
    """A helper is called with ``query=``, but it takes the connection and the query by position."""


@dataclass
class FileScan:
    calls: list[Call] = field(default_factory=list)
    skipped_calls: int = 0
    scope: Scope = field(default_factory=lambda: Scope(None))
    """The names at the top level of the file."""
    tree: ast.Module = field(default_factory=lambda: ast.Module(body=[], type_ignores=[]))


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
        self.found: list[tuple[ast.Call, Scope]] = []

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
        result = FileScan(tree=self.tree)
        self._visit(self.tree, result.scope)
        for node, scope in self.found:
            helper = HELPERS.get(scope.full_name(node.func) or "")
            if helper is None and not (isinstance(node.func, ast.Attribute) and node.func.attr in METHODS):
                continue
            call = self._read_call(node, scope, helper)
            if call is None:
                result.skipped_calls += 1
            else:
                result.calls.append(call)
        result.calls.sort(key=lambda c: c.line)
        return result

    # --- walking the code: which names get which values ---

    def _visit(self, node: ast.AST, scope: Scope) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            inner = Scope(scope)
            if not isinstance(node, ast.Lambda):
                scope.bind(node.name, None)
                self._visit_all(node.decorator_list, scope)
            arguments = node.args
            self._visit_all([*arguments.defaults, *[d for d in arguments.kw_defaults if d]], scope)
            for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
                inner.bind(argument.arg, argument)
            for collected in (arguments.vararg, arguments.kwarg):  # the hint is for each item, not for the name
                if collected:
                    inner.bind(collected.arg, None)
            self._visit_all([node.body] if isinstance(node, ast.Lambda) else node.body, inner)
        elif isinstance(node, ast.ClassDef):
            scope.bind(node.name, node)
            self._visit_all([*node.decorator_list, *node.bases, *node.keywords], scope)
            scope.classes[node] = Scope(scope, is_class=True)
            self._visit_all(node.body, scope.classes[node])
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            self._visit_all(ast.iter_child_nodes(node), Scope(scope))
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

    def _visit_other(self, node: ast.AST, scope: Scope) -> None:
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
            self.found.append((node, scope))
        self._visit_all(ast.iter_child_nodes(node), scope)

    def _visit_all(self, nodes: Union[Sequence[ast.AST], Iterator[ast.AST]], scope: Scope) -> None:
        for node in nodes:
            self._visit(node, scope)

    def _read_import(self, node: Union[ast.Import, ast.ImportFrom], scope: Scope) -> None:
        for alias in node.names:
            if isinstance(node, ast.Import):
                first = alias.name.split(".")[0]
                self.imports.add(first)
                scope.bind(alias.asname or first, Imported(alias.name if alias.asname else first))
            else:
                before = "." * node.level + (f"{node.module}." if node.module else "")
                scope.bind(alias.asname or alias.name, Imported(before + alias.name))
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            self.imports.add(node.module.split(".")[0])

    # --- reading one call ---

    def _read_call(self, node: ast.Call, scope: Scope, helper: Optional[str]) -> Optional[Call]:
        """``None`` if the call does not look like it has anything to do with SQL."""
        near_database = bool(self.imports & (KNOWN_DRIVERS | OTHER_DRIVERS))
        if helper:
            query = node.args[1] if len(node.args) > 1 else _keyword(node, "query")
        else:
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
        style = "helper" if helper else self._style(node, text)
        lines = {*range(node.lineno, (node.end_lineno or node.lineno) + 1), *(text.lines if text else ())}
        return Call(
            line=node.lineno,
            style=style,
            text=text,
            kind=kind,
            values=self._helper_values(node, scope, helper) if helper else self._values(node, style, scope),
            returns=self._returns(node, scope, helper),
            ignored=bool(lines & self.ignore_lines),
            helper=helper,
            missing_position=helper is not None and len(node.args) < 2,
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

    def _text(self, node: ast.AST, scope: Scope, depth: int = 0) -> Optional[Text]:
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
            return self._text(found, found_in, depth + 1) if isinstance(found, ast.AST) and found_in else None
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

    def _visible_start(self, node: Binding, scope: Optional[Scope], depth: int = 0) -> Optional[str]:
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

    def _other_file_name(self, node: ast.expr, scope: Scope) -> Optional[str]:
        """How the code writes the query, such as ``queries.GET_USER``, if it is imported."""
        found: Binding = node
        found_in: Optional[Scope] = scope
        for _ in range(20):
            while isinstance(found, ast.Attribute):
                found = found.value
            if not isinstance(found, ast.Name) or found_in is None:
                return None
            if not found_in.knows(found.id):
                return ast.unparse(node) if found_in.knows("*") else None
            found, found_in = found_in.find(found.id)
            if isinstance(found, Imported):
                return ast.unparse(node)
        return None

    # --- the values passed with the query ---

    def _returns(self, node: ast.Call, scope: Scope, helper: Optional[str]) -> Optional[tuple[ast.expr, Scope]]:
        found = _keyword(node, "returns") if helper in ("fetch_one", "fetch_all") else None
        return None if found is None or (isinstance(found, ast.Constant) and found.value is None) else (found, scope)

    def _helper_values(self, node: ast.Call, scope: Scope, helper: str) -> tuple[Values, ...]:
        if any(k.arg is None for k in node.keywords) or any(isinstance(a, ast.Starred) for a in node.args):
            return (HIDDEN,)
        if len(node.args) > 2:
            return (Values(count=len(node.args) - 2),)
        types = {k.arg: type_of_value(k.value, scope) for k in node.keywords if k.arg}
        if helper != "execute":
            types.pop("returns", None)
        return (Values(names=frozenset(types), named_types=types),)

    def _values(self, node: ast.Call, style: Style, scope: Scope) -> tuple[Values, ...]:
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
            return (_read_values(passed, scope),)
        if isinstance(passed, (ast.List, ast.Tuple)):
            rows = [_read_values(row, scope) for row in passed.elts]
            return tuple(replace(r, row=i) for i, r in enumerate(rows, 1)) or (HIDDEN,)
        if isinstance(passed, (ast.ListComp, ast.GeneratorExp)):
            return (_read_values(passed.elt, Scope(None)),)  # its names belong to the loop, so show no types
        return (HIDDEN,)


def _read_values(node: ast.expr, scope: Scope) -> Values:
    if isinstance(node, (ast.Tuple, ast.List)):
        if any(isinstance(e, ast.Starred) for e in node.elts):
            return HIDDEN
        return Values(count=len(node.elts), types=tuple(type_of_value(e, scope) for e in node.elts))
    if isinstance(node, ast.Dict):
        types = {
            key.value: type_of_value(value, scope)
            for key, value in zip(node.keys, node.values)
            if isinstance(key, ast.Constant) and isinstance(key.value, str)
        }
        plain = all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in node.keys)
        return Values(names=frozenset(types), named_types=types) if plain else HIDDEN
    return HIDDEN


def _keyword(node: ast.Call, *names: str) -> Optional[ast.expr]:
    return next((k.value for k in node.keywords if k.arg in names), None)
