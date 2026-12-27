"""What a name means at a certain place in Python code, without running the code."""

from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass, field
from typing import Optional, Union


@dataclass(frozen=True)
class Imported:
    """A name that comes from an import. ``path``: such as ``datetime.date`` or ``.queries.GET_USER``."""

    path: str


Binding = Union[ast.AST, Imported, None]


@dataclass
class Scope:
    parent: Optional[Scope]
    is_class: bool = False
    names: dict[str, list[Binding]] = field(default_factory=dict)
    """Each time a name gets a value. ``None``: a value that cannot be followed."""
    outer_names: set[str] = field(default_factory=set)
    classes: dict[ast.ClassDef, Scope] = field(default_factory=dict)
    """The inside of each class defined here."""

    def bind(self, name: str, value: Binding) -> None:
        if name in self.outer_names:  # global or nonlocal: it changes somewhere else
            scope = self.parent
            while scope is not None:
                scope.names.setdefault(name, []).append(None)
                scope = scope.parent
        else:
            self.names.setdefault(name, []).append(value)

    def find(self, name: str) -> tuple[Binding, Optional[Scope]]:
        """The only value a name ever gets, and where. ``None`` if it changes or is unknown."""
        scope: Optional[Scope] = self
        while scope is not None:
            if name in scope.names and (scope is self or not scope.is_class):
                values = scope.names[name]
                return (values[0], scope) if len(values) == 1 else (None, None)
            scope = scope.parent
        return None, None

    def knows(self, name: str) -> bool:
        return name in self.names or (self.parent is not None and self.parent.knows(name))

    def full_name(self, node: ast.AST) -> Optional[str]:
        """Where a name comes from, such as ``builtins.int`` or ``datetime.date``. ``None`` if unclear."""
        if isinstance(node, ast.Attribute):
            before = self.full_name(node.value)
            return f"{before}.{node.attr}" if before else None
        if not isinstance(node, ast.Name):
            return None
        if not self.knows(node.id):
            star, _ = self.find("*")
            if isinstance(star, Imported) and not hasattr(builtins, node.id):  # from sqlvouch import *
                return f"{star.path[:-1]}{node.id}"
            return f"builtins.{node.id}"
        found, _ = self.find(node.id)
        return found.path if isinstance(found, Imported) else None
