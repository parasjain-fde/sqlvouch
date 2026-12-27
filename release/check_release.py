"""Stop a release that is not ready. Used by the release workflow, before anything is built.

    python release/check_release.py testpypi 0.1.0rc1
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def problems(target: str, typed: str, project: str, readme: str) -> list[str]:
    """``project`` and ``readme``: the text of pyproject.toml and README.md."""
    found = []
    version = re.search(r'^version = "(.+)"$', project, re.MULTILINE)
    if version is None or typed != version[1]:
        found.append(f"You typed {typed!r}, but pyproject.toml has {version[1] if version else 'no version'!r}.")
    if "Private :: Do Not Upload" in project:
        found.append('pyproject.toml still has the "Do Not Upload" line.')
    if target not in ("testpypi", "pypi"):
        found.append(f"Unknown target {target!r}.")
    if target == "pypi":
        if not re.fullmatch(r"\d+\.\d+\.\d+", typed):
            found.append("Only a final version such as 0.1.0 goes to PyPI. Practice versions go to TestPyPI.")
        if "not on PyPI yet" in readme:
            found.append('README.md still says "not on PyPI yet".')
    return found


if __name__ == "__main__":
    root = Path(__file__).parent.parent
    texts = [(root / name).read_text(encoding="utf-8") for name in ("pyproject.toml", "README.md")]
    found = problems(sys.argv[1], sys.argv[2], *texts)
    for problem in found:
        print(f"::error::{problem}")
    sys.exit(1 if found else 0)
