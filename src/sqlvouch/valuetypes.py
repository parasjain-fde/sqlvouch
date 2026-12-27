"""The Python type of a value, when the code shows it: a literal, or an argument with a type hint."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from sqlvouch.scopes import Scope

KNOWN = {
    "builtins.int": "int",
    "builtins.float": "float",
    "builtins.str": "str",
    "builtins.bool": "bool",
    "builtins.bytes": "bytes",
    "decimal.Decimal": "Decimal",
    "datetime.date": "date",
    "datetime.datetime": "datetime",
    "datetime.time": "time",
    "datetime.timedelta": "timedelta",
    "uuid.UUID": "UUID",
}


@dataclass(frozen=True)
class PyType:
    name: str
    """``None`` as a name means the value is always ``None``."""
    is_list: bool = False
    optional: bool = False
    """The value may also be ``None``."""
    literal: object = None
    """The value itself, if it is written in the code."""

    def __str__(self) -> str:
        return f"list[{self.name}]" if self.is_list else self.name


def type_of_value(node: ast.AST, scope: Scope, depth: int = 0) -> Optional[PyType]:
    """``None`` if the type cannot be seen."""
    if depth > 20:  # such as a = b; b = a
        return None
    if isinstance(node, ast.Constant):
        name = type(node.value).__name__
        if node.value is None:
            return PyType("None")
        return PyType(name, literal=node.value) if f"builtins.{name}" in KNOWN else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        value = node.operand.value
        if type(value) in (int, float):
            return PyType(type(value).__name__, literal=-value)  # type: ignore[operator]
        return None
    if isinstance(node, ast.Dict):
        return PyType("dict")
    if isinstance(node, ast.List):
        if node.elts and all(isinstance(e, ast.Dict) for e in node.elts):
            return PyType("dict", is_list=True)
        items = [type_of_value(e, scope, depth + 1) for e in node.elts]
        names = {i.name if i and not i.is_list and i.literal is not None else None for i in items}
        only = names.pop() if len(names) == 1 else None
        return PyType(only, is_list=True, literal=[i.literal for i in items if i]) if only else None
    if isinstance(node, ast.Name):
        found, found_in = scope.find(node.id)
        if isinstance(found, ast.arg) and found_in is not None and found_in.parent is not None:
            return type_of_hint(found.annotation, found_in.parent) if found.annotation else None
        if isinstance(found, ast.AST) and found_in is not None:
            known = type_of_value(found, found_in, depth + 1)
            return None if known and known.is_list and known.literal is not None else known  # a list can change later
    return None


def type_of_hint(node: ast.expr, scope: Scope) -> Optional[PyType]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):  # a hint in quotes
        try:
            return type_of_hint(ast.parse(node.value, mode="eval").body, scope)
        except (SyntaxError, ValueError):
            return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _union([node.left, node.right], scope)
    if isinstance(node, ast.Subscript):
        outer = scope.full_name(node.value)
        if outer in ("builtins.dict", "typing.Dict"):
            return PyType("dict")
        inner = node.slice
        if outer == "typing.Optional":
            return _with_none(type_of_hint(inner, scope))
        if outer == "typing.Union":
            return _union(inner.elts if isinstance(inner, ast.Tuple) else [inner], scope)
        if outer in ("builtins.list", "typing.List"):
            item = type_of_hint(inner, scope)
            return PyType(item.name, is_list=True) if item and not item.is_list and not item.optional else None
        return None
    full_name = scope.full_name(node) or ""
    name = "dict" if full_name in ("builtins.dict", "typing.Dict") else KNOWN.get(full_name)
    return PyType(name) if name else None


def _union(parts: Sequence[ast.expr], scope: Scope) -> Optional[PyType]:
    others = [p for p in parts if not (isinstance(p, ast.Constant) and p.value is None)]
    if len(others) != 1:
        return None
    found = type_of_hint(others[0], scope)
    return found if len(others) == len(parts) else _with_none(found)


def _with_none(found: Optional[PyType]) -> Optional[PyType]:
    return PyType(found.name, found.is_list, optional=True) if found else None
