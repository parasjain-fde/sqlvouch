"""What a check reports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Level = Literal["error", "warning", "unchecked"]
Status = Literal["pass", "partial", "fail", "unchecked", "ignored"]


@dataclass(frozen=True)
class Finding:
    """One thing to tell the user about a query."""

    code: str
    """Stable name for this kind of finding, such as ``unknown-column``."""
    level: Level
    message: str


@dataclass(frozen=True)
class QueryResult:
    """The outcome for one query.

    ``pass``: everything was checked and is right (there may be warnings).
    ``partial``: nothing is wrong, but something could not be checked.
    ``fail``: at least one error.
    ``unchecked``: the query could not be checked at all.
    ``ignored``: skipped because of a ``# sqlvouch: ignore`` comment.
    """

    status: Status
    findings: tuple[Finding, ...] = ()
