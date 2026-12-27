"""Settings in the app's own code that change how psycopg sends or reads values.

Which connection they end up on is only known while the app runs, so they count for the whole project.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Optional

import psycopg

CLIENT_CURSORS = {"ClientCursor", "AsyncClientCursor", "ClientCursorMixin"}
ANY_TYPE = "*"


@dataclass(frozen=True)
class AppSetup:
    """Each setting, with the first place it is found, such as ``app/db.py:12``."""

    client_cursor: Optional[str] = None
    """Where a cursor is used that puts the values into the query text itself."""
    loaders: Mapping[str, str] = field(default_factory=dict)
    """PostgreSQL types that the app reads in its own way. ``*``: the code does not show which type."""

    def loader_for(self, type_name: str) -> Optional[str]:
        """Where the app changes how this type, or a list of it, is read."""
        item = type_name[:-2] if type_name.endswith("[]") else type_name
        return self.loaders.get(type_name) or self.loaders.get(item) or self.loaders.get(ANY_TYPE)


def find_setup(files: Mapping[str, ast.Module]) -> AppSetup:
    client_cursor: Optional[str] = None
    loaders: dict[str, str] = {}
    for name, tree in files.items():
        for node in ast.walk(tree):
            if client_cursor is None and _mentions_client_cursor(node):
                client_cursor = f"{name}:{getattr(node, 'lineno', 1)}"
        for type_name, line in _loaders(tree):
            loaders.setdefault(type_name, f"{name}:{line}")
    return AppSetup(client_cursor, loaders)


def _mentions_client_cursor(node: ast.AST) -> bool:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any(alias.name.split(".")[-1] in CLIENT_CURSORS for alias in node.names)
    name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
    return name in CLIENT_CURSORS


def _loaders(tree: ast.Module) -> Iterator[tuple[str, int]]:
    called = set()
    for node in ast.walk(tree):  # a call is always visited before the name it calls
        if isinstance(node, ast.Call) and _is_register_loader(node.func):
            called.add(node.func)
            given = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "oid"), None)
            yield _type_name(given), node.lineno
        elif isinstance(node, ast.Attribute) and _is_register_loader(node) and node not in called:
            yield ANY_TYPE, node.lineno


def _is_register_loader(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "register_loader"


def _type_name(node: Optional[ast.expr]) -> str:
    """PostgreSQL's full name of the type: ``int4`` and ``23`` are both ``integer``."""
    value = node.value if isinstance(node, ast.Constant) else None
    if not isinstance(value, (str, int)):
        return ANY_TYPE
    known = psycopg.adapters.types.get(value)
    if known:
        return known.regtype
    return value if isinstance(value, str) else ANY_TYPE
