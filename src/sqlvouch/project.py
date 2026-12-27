"""Which files to check: settings, and folders to skip."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlvouch.results import SetupError

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

SKIPPED_NAMES = {"build", "dist", "site-packages"}


@dataclass
class Files:
    paths: list[Path] = field(default_factory=list)
    skipped_folders: list[str] = field(default_factory=list)


def read_exclude(folder: Path) -> set[str]:
    """The ``exclude`` setting from ``[tool.sqlvouch]``, as paths with forward slashes."""
    path = folder / "pyproject.toml"
    if not path.is_file():
        return set()
    try:
        data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise SetupError("pyproject.toml cannot be read. Check that it is valid TOML.") from None
    tool = data.get("tool", {})
    settings = tool.get("sqlvouch", {}) if isinstance(tool, dict) else {}
    if not isinstance(settings, dict):
        raise SetupError("[tool.sqlvouch] in pyproject.toml must be a table.")
    for name in settings:
        if name != "exclude":
            raise SetupError(  # the value is never shown: it may hold a password
                f'Unknown setting "{name}" in [tool.sqlvouch] in pyproject.toml. The only setting is "exclude". '
                "The database address goes in the DATABASE_URL environment variable, not in this file."
            )
    exclude = settings.get("exclude", [])
    if not isinstance(exclude, list) or not all(isinstance(e, str) for e in exclude):
        raise SetupError('"exclude" in [tool.sqlvouch] must be a list of folders, such as ["old", "scripts/tmp"].')
    return {os.path.normpath(e).replace("\\", "/") for e in exclude}


def find_files(folder: Path, exclude: set[str]) -> Files:
    found = Files()
    for current, folders, names in os.walk(folder):
        here = Path(current)
        keep = []
        for name in sorted(folders):
            relative = (here / name).relative_to(folder).as_posix()
            hidden = name.startswith(".") or name in SKIPPED_NAMES
            if hidden or relative in exclude or (here / name / "pyvenv.cfg").is_file():
                found.skipped_folders.append(relative)
            else:
                keep.append(name)
        folders[:] = keep
        found.paths += [here / name for name in sorted(names) if name.endswith(".py")]
    return found
