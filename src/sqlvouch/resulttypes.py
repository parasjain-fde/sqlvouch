"""What ``returns=`` declares, read from the source code. The code is never imported or run."""

from __future__ import annotations

import ast
import builtins
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional, Union

from sqlvouch.scopes import Scope
from sqlvouch.valuetypes import KNOWN, type_of_hint

_PLAIN_OPTIONS = {"init", "repr", "eq", "order", "unsafe_hash", "frozen", "match_args", "kw_only", "slots", "weakref_slot"}
# With one of these, a class may take or change its values in its own way.
_OWN_WAY = {"__init__", "__new__", "__post_init__", "__setattr__", "__getattribute__", "__init_subclass__"}
_MOST_STEPS = 10


@dataclass(frozen=True)
class Hint:
    """A type hint of a result. ``name=None``: not a type that is known here."""

    name: Optional[str]
    is_list: bool = False
    allows_none: bool = False
    anything: bool = False
    """``Any`` or ``object``: every value fits."""

    def __str__(self) -> str:
        return f"list[{self.name}]" if self.is_list else str(self.name)


@dataclass(frozen=True)
class ResultType:
    kind: Literal["dataclass", "single", "wrong", "not-visible"]
    name: str = ""
    fields: tuple[tuple[str, Hint], ...] = ()
    """The fields of a dataclass."""
    optional_fields: frozenset[str] = frozenset()
    """Fields with a default, so the query may leave them out."""
    hint: Hint = Hint(None)
    """The type of a single value."""


@dataclass(frozen=True)
class _Class:
    node: ast.ClassDef
    scope: Scope
    path: Optional[Path]


class _Unreadable(Exception):
    pass


class ResultTypes:
    """Finds the class behind ``returns=``, also in other files of the project."""

    def __init__(self, files: Mapping[Path, Scope], folder: Optional[Path] = None) -> None:
        self.files = files
        self.folder = folder

    def read(self, returns: Optional[tuple[ast.expr, Scope]], path: Optional[Path]) -> Optional[ResultType]:
        """``None`` if the call has no ``returns=``."""
        if returns is None:
            return None
        node, scope = returns
        name = ast.unparse(node)
        try:
            found = self._find(node, scope, path)
            if isinstance(found, _Class):
                return self._read_class(found)
        except _Unreadable:
            return ResultType("not-visible", name)
        if found in KNOWN:
            return ResultType("single", name, hint=Hint(KNOWN[found]))
        return ResultType("wrong", name)

    def _find(self, node: ast.AST, scope: Scope, path: Optional[Path], steps: int = 0) -> Union[str, _Class]:
        """The class, or the full name of something that is not a class in this project."""
        if steps > _MOST_STEPS:
            raise _Unreadable
        if isinstance(node, ast.Name):
            found, found_in = scope.find(node.id)
            if isinstance(found, ast.ClassDef) and found_in is not None:
                return _Class(found, found_in, path)
            if isinstance(found, (ast.Name, ast.Attribute)) and found_in is not None:  # such as U = User
                return self._find(found, found_in, path, steps + 1)
        elif isinstance(node, (ast.Constant, ast.BinOp)):
            return "a value"
        elif isinstance(node, ast.Subscript):
            outer = scope.full_name(node.value) or ""
            if outer.startswith("typing.") or outer in ("builtins.list", "builtins.dict", "builtins.tuple"):
                return outer
            raise _Unreadable
        full_name = scope.full_name(node)
        if full_name is None:
            raise _Unreadable
        if full_name in KNOWN:
            return full_name
        if full_name.startswith("builtins."):
            if hasattr(builtins, full_name[9:]):
                return full_name
            raise _Unreadable
        return self._find_in_project(full_name, path, steps)

    def _find_in_project(self, full_name: str, path: Optional[Path], steps: int) -> _Class:
        """Follow ``shop.models.User`` or ``..models.User`` to its file."""
        if steps > _MOST_STEPS:
            raise _Unreadable
        dots = len(full_name) - len(full_name.lstrip("."))
        *module, name = full_name[dots:].split(".")
        if path is None or self.folder is None or (not dots and module[0] in getattr(sys, "stdlib_module_names", ())):
            raise _Unreadable
        inside = [p for p in path.parents if p == self.folder or self.folder in p.parents]
        if dots:
            roots = inside[dots - 1 : dots]
        else:
            roots = [*inside, self.folder / "src"]
        places = set()
        for root in roots:
            place = root.joinpath(*module)
            places |= {place / "__init__.py", *([place.parent / f"{module[-1]}.py"] if module else [])}
        found = [p for p in places if p.is_file()]
        if len(found) != 1 or found[0] not in self.files:  # not in the project, skipped, or more than one fits
            raise _Unreadable
        scope = self.files[found[0]]
        if not scope.knows(name) and not scope.knows("*"):
            raise _Unreadable
        result = self._find(ast.Name(name, ast.Load()), scope, found[0], steps + 1)
        if isinstance(result, _Class):
            return result
        raise _Unreadable

    def _read_class(self, found: _Class) -> ResultType:
        node = found.node
        if not (node.decorator_list or node.keywords or [b for b in node.bases if not _is_object(b, found.scope)]):
            return ResultType("wrong", node.name)
        fields: dict[str, tuple[Hint, bool]] = {}
        self._read_fields(found, fields, 0)
        return ResultType(
            "dataclass",
            node.name,
            tuple((name, hint) for name, (hint, _) in fields.items()),
            frozenset(name for name, (_, has_default) in fields.items() if has_default),
        )

    def _read_fields(self, found: _Class, fields: dict[str, tuple[Hint, bool]], steps: int) -> None:
        """Add the fields of a dataclass. Raises ``_Unreadable`` if anything about the class is unusual."""
        node, scope = found.node, found.scope
        bases = [b for b in node.bases if not _is_object(b, scope)]
        if steps > _MOST_STEPS or node.keywords or len(node.decorator_list) != 1 or len(bases) > 1:
            raise _Unreadable
        _check_decorator(node.decorator_list[0], scope)
        for base in bases:
            parent = self._find(base, scope, found.path)
            if not isinstance(parent, _Class):
                raise _Unreadable
            self._read_fields(parent, fields, steps + 1)
        inner = scope.classes[node]
        others: set[str] = set()
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                name = item.target.id
                outer = item.annotation.value if isinstance(item.annotation, ast.Subscript) else item.annotation
                kind = inner.full_name(_unquoted(outer))
                if kind in ("typing.ClassVar", "dataclasses.KW_ONLY"):
                    others.add(name)
                    continue
                if kind == "dataclasses.InitVar" or name.startswith("__") or "InitVar" in ast.unparse(item.annotation):
                    raise _Unreadable
                fields[name] = (read_hint(item.annotation, inner), _has_default(item.value, inner))
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                others.add(item.name)
            elif isinstance(item, ast.Assign) and all(isinstance(t, ast.Name) for t in item.targets):
                others.update(t.id for t in item.targets if isinstance(t, ast.Name))
            elif not isinstance(item, ast.Pass) and not (
                isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)
            ):
                raise _Unreadable
        if others & (_OWN_WAY | set(fields)):
            raise _Unreadable


def _is_object(node: ast.expr, scope: Scope) -> bool:
    return scope.full_name(node) == "builtins.object"


def _check_decorator(node: ast.expr, scope: Scope) -> None:
    if isinstance(node, ast.Call):
        for option in node.keywords:
            plain = option.arg in _PLAIN_OPTIONS and isinstance(option.value, ast.Constant)
            if not plain or (option.arg == "init" and not getattr(option.value, "value", None)):
                raise _Unreadable
        if node.args:
            raise _Unreadable
        node = node.func
    if scope.full_name(node) != "dataclasses.dataclass":
        raise _Unreadable


def _has_default(value: Optional[ast.expr], scope: Scope) -> bool:
    if value is None:
        return False
    if isinstance(value, ast.Call):
        name = scope.full_name(value.func)
        if name in KNOWN:  # such as Decimal("0")
            return True
        if name != "dataclasses.field" or value.args:
            raise _Unreadable
        options = {k.arg for k in value.keywords}
        if None in options or "init" in options:
            raise _Unreadable
        return bool(options & {"default", "default_factory"})
    if isinstance(value, (ast.Constant, ast.UnaryOp, ast.BinOp, ast.Tuple)):
        return True
    raise _Unreadable  # it may be the result of field(...) from somewhere else


def _unquoted(node: ast.expr) -> ast.expr:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return ast.parse(node.value, mode="eval").body
        except (SyntaxError, ValueError):
            pass
    return node


def read_hint(node: ast.expr, scope: Scope) -> Hint:
    node = _unquoted(node)
    if isinstance(node, ast.Constant) and node.value is None:
        return Hint("None", allows_none=True)
    outer = scope.full_name(node.value if isinstance(node, ast.Subscript) else node)
    if outer in ("typing.Any", "builtins.object"):
        return Hint("object", allows_none=True, anything=True)
    parts: list[ast.expr] = []
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        parts = [node.left, node.right]
    elif isinstance(node, ast.Subscript) and outer == "typing.Optional":
        parts = [node.slice, ast.Constant(None)]
    elif isinstance(node, ast.Subscript) and outer == "typing.Union":
        parts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
    if parts:
        hints = [read_hint(p, scope) for p in parts]
        others = [h for h in hints if h.name != "None"]
        for hint in others:
            if hint.anything:
                return hint
        allows_none = any(h.allows_none for h in hints)
        if len(others) == 1:
            return Hint(others[0].name, others[0].is_list, allows_none)
        return Hint(None, allows_none=allows_none)
    if outer in ("builtins.list", "typing.List"):
        inner = read_hint(node.slice, scope) if isinstance(node, ast.Subscript) else Hint("object", anything=True)
        return Hint("object" if inner.anything else None if inner.is_list else inner.name, is_list=True)
    known = type_of_hint(node, scope)
    return Hint(known.name) if known and known.name in KNOWN.values() else Hint(None)


