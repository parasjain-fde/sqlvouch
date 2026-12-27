"""The ``sqlvouch`` command."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Optional


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command and return its exit code: 0 no errors, 1 query errors, 2 setup errors."""
    raise NotImplementedError("sqlvouch check is built in step 2")
