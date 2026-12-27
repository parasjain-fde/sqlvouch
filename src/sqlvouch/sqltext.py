"""Read SQL text without a database: split it into tokens, find values, classify statements.

This is not a parser. PostgreSQL decides whether SQL is right. These functions only answer
questions PostgreSQL cannot, such as "is this text SQL at all?".
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from difflib import get_close_matches
from functools import lru_cache
from typing import Literal, Optional

Kind = Literal["word", "quoted", "string", "percent", "colon", "dollar", "symbol"]

ROW_STATEMENTS = {"SELECT", "INSERT", "UPDATE", "DELETE", "MERGE", "WITH", "VALUES", "TABLE"}
OTHER_STATEMENTS = set(
    """ABORT ALTER ANALYZE BEGIN CALL CHECKPOINT CLOSE CLUSTER COMMENT COMMIT COPY CREATE DEALLOCATE DECLARE DISCARD
    DO DROP END EXECUTE EXPLAIN FETCH GRANT IMPORT LISTEN LOAD LOCK MOVE NOTIFY PREPARE REASSIGN REFRESH REINDEX
    RELEASE RESET REVOKE ROLLBACK SAVEPOINT SECURITY SET SHOW START TRUNCATE UNLISTEN VACUUM""".split()
)
SCHEMA_OBJECTS = set(
    """DATABASE EXTENSION FUNCTION INDEX MATERIALIZED POLICY ROLE SCHEMA SEQUENCE TABLE TEMP TEMPORARY TRIGGER TYPE
    UNIQUE UNLOGGED USER VIEW""".split()
)
OFTEN_MISSPELLED = ["SELECT", "INSERT", "UPDATE", "DELETE", "MERGE", "VALUES"]

# As in PostgreSQL, every character outside ASCII can be part of a name.
_TOKEN = re.compile(
    r"""
    (?P<space>\s+|--[^\n]*)
  | (?P<comment>/\*)
  | (?P<string>[eE]'(?:[^'\\]|\\.|'')*' | '(?:[^']|'')*')
  | (?P<quoted>"(?:[^"]|"")*")
  | (?P<dollar_string>\$(?P<tag>(?:[^\W\d]\w*)?)\$.*?\$(?P=tag)\$)
  | (?P<dollar>\$\d+)
  | (?P<percent>%\([^)]*\)[sbt] | %[sbt](?!\w))
  | (?P<cast>::|:=)
  | (?P<colon>(?<![\w\])\x80-\U0010ffff]):[a-zA-Z_\x80-\U0010ffff][\w\x80-\U0010ffff]*)
  | (?P<word>[a-zA-Z_\x80-\U0010ffff][\w$\x80-\U0010ffff]*)
  | (?P<number>\d[\w.]*)
  | (?P<symbol>.)
    """,
    re.VERBOSE | re.DOTALL,
)
_KINDS: dict[str, Kind] = {
    "string": "string",
    "dollar_string": "string",
    "quoted": "quoted",
    "dollar": "dollar",
    "percent": "percent",
    "colon": "colon",
    "word": "word",
}


@dataclass(frozen=True)
class Token:
    kind: Kind
    text: str
    start: int
    depth: int
    """How many brackets are open around this token."""

    def is_word(self, *words: str) -> bool:
        return self.kind == "word" and self.text.upper() in words

    @property
    def name(self) -> str:
        """The name PostgreSQL would look up: unquoted names are lower case."""
        return self.text[1:-1].replace('""', '"') if self.kind == "quoted" else self.text.lower()


def tokenize(sql: str) -> list[Token]:
    """Split SQL into tokens, leaving out spaces and comments."""
    return list(_tokenize(sql))


@lru_cache(maxsize=256)
def _tokenize(sql: str) -> tuple[Token, ...]:
    tokens: list[Token] = []
    position = depth = 0
    while position < len(sql):
        match = _TOKEN.match(sql, position)
        assert match is not None  # the last alternative matches any character
        group = match.lastgroup if match.lastgroup != "tag" else "dollar_string"
        if group == "comment":
            position = _end_of_comment(sql, position)
            continue
        if group != "space":
            text = match.group()
            if text in (")", "]"):
                depth = max(0, depth - 1)
            tokens.append(Token(_KINDS.get(group or "", "symbol"), text, position, depth))
            if text in ("(", "["):
                depth += 1
        position = match.end()
    return tuple(tokens)


def _end_of_comment(sql: str, start: int) -> int:
    """PostgreSQL comments can contain other comments."""
    depth = 0
    for mark in re.compile(r"/\*|\*/").finditer(sql, start):
        depth += 1 if mark.group() == "/*" else -1
        if depth == 0:
            return mark.end()
    return len(sql)


# --- what kind of text is this? ----------------------------------------------

TextKind = Literal["rows", "several", "other-statement", "misspelled", "not-sql"]


def classify(tokens: Sequence[Token], near_database: bool) -> TextKind:
    """``near_database``: the file imports a database driver. Without one, ask for more than one SQL word."""
    words = [t for t in tokens if t.text != "("]
    if not words or words[0].kind != "word":
        return "not-sql"
    first = words[0].text.upper()
    if first in ROW_STATEMENTS:
        if not near_database and not _has_sql_shape(words):
            return "not-sql"
        ends = [i for i, t in enumerate(tokens) if t.text == ";" and t.depth == 0]
        return "several" if ends and any(t.text != ";" for t in tokens[ends[0] :]) else "rows"
    if first in OTHER_STATEMENTS:
        known = near_database or (len(words) > 1 and words[1].is_word(*SCHEMA_OBJECTS))
        return "other-statement" if known else "not-sql"
    if near_database and get_close_matches(first, OFTEN_MISSPELLED, n=1, cutoff=0.8):
        return "misspelled"
    return "not-sql"


def _has_sql_shape(words: Sequence[Token]) -> bool:
    first = words[0].text.upper()
    second = words[1].text.upper() if len(words) > 1 else ""
    if first in ("INSERT", "MERGE"):
        return second == "INTO"
    if first == "DELETE":
        return second == "FROM"
    needed = {"SELECT": "FROM", "UPDATE": "SET", "WITH": "AS"}.get(first)
    return needed is not None and any(t.is_word(needed) for t in words[1:])


def statements_without_where(tokens: Sequence[Token]) -> list[str]:
    """``UPDATE`` and ``DELETE`` statements, also inside ``WITH``, that have no ``WHERE`` of their own."""
    found = []
    for i, token in enumerate(tokens):
        if not token.is_word("UPDATE", "DELETE"):
            continue
        # A statement starts the text, follows "(", or follows the ")" that ends a WITH list.
        # This leaves out FOR UPDATE, ON DELETE, DO UPDATE and THEN DELETE.
        if i > 0 and tokens[i - 1].text not in ("(", ")", ";"):
            continue
        for later in tokens[i + 1 :]:
            if later.depth < token.depth or (later.depth == token.depth and later.text == ";"):
                found.append(token.text.upper())
                break
            if later.depth == token.depth and later.is_word("WHERE"):
                break
        else:
            found.append(token.text.upper())
    return found


def names_in(tokens: Sequence[Token]) -> list[tuple[str, ...]]:
    """Every name in the query, such as ``("users",)`` or ``("mission", "telemetry")``."""
    names = []
    i = 0
    while i < len(tokens):
        chain = name_at(tokens, tokens[i].start)
        if chain:
            names.append(chain)
        i += max(1, 2 * len(chain) - 1)
    return names


def name_at(tokens: Sequence[Token], position: int) -> tuple[str, ...]:
    """The name that starts at ``position``, with the parts before each dot, or ``()``."""
    start = next((i for i, t in enumerate(tokens) if t.start == position), None)
    parts: list[str] = []
    while start is not None and start < len(tokens) and tokens[start].kind in ("word", "quoted"):
        parts.append(tokens[start].name)
        start = start + 2 if start + 1 < len(tokens) and tokens[start + 1].text == "." else None
    return tuple(parts)


def created_names(tokens: Sequence[Token]) -> set[str]:
    """Tables, views and functions that this SQL creates."""
    created = set()
    for i, token in enumerate(tokens):
        if not token.is_word("CREATE"):
            continue
        j = i + 1
        kinds = ("TABLE", "VIEW", "FUNCTION")
        before = ("OR", "REPLACE", "GLOBAL", "LOCAL", "TEMP", "TEMPORARY", "UNLOGGED", "MATERIALIZED", "RECURSIVE")
        while j < len(tokens) and tokens[j].is_word(*before):
            j += 1
        if j >= len(tokens) or not tokens[j].is_word(*kinds):
            continue
        j += 1
        while j < len(tokens) and tokens[j].is_word("IF", "NOT", "EXISTS"):
            j += 1
        name = name_at(tokens, tokens[j].start) if j < len(tokens) else ()
        if name:
            created.add(name[-1])
    return created


# --- values ------------------------------------------------------------------


@dataclass(frozen=True)
class Converted:
    """SQL with every value written as ``$1``, ``$2``..., as PostgreSQL needs it."""

    sql: str
    origins: Optional[list[int]] = None
    """For each character of ``sql``, its position in the original text. ``None``: nothing moved."""
    written: tuple[str, ...] = ()
    """How value 1, 2... is written in the original text."""
    names: Optional[tuple[str, ...]] = None
    """The value names, if the query uses names."""

    def original_position(self, position: int) -> int:
        if self.origins is None or not self.origins:
            return position
        return self.origins[min(position, len(self.origins) - 1)]


class PlaceholderError(Exception):
    """A ``%`` that psycopg refuses."""


_PSYCOPG = re.compile(r"%(?:\(([^)]+)\)(.)|(.))?", re.DOTALL)


def convert_percent(sql: str) -> Converted:
    """Convert ``%s`` and ``%(name)s`` exactly as psycopg does, which also looks inside quotes and comments."""
    pieces: list[tuple[int, int, str]] = []
    written: list[str] = []
    names: list[str] = []
    positional = False
    for match in _PSYCOPG.finditer(sql):
        name, name_format, plain = match.groups()
        if plain == "%":
            pieces.append((match.start(), match.end(), "%"))
            continue
        if (name_format or plain) not in ("s", "b", "t"):
            raise PlaceholderError("a % sign must be written as %% when values are passed")
        if name is None:
            positional = True
            written.append(match.group())
            number = len(written)
        else:
            if name not in names:
                names.append(name)
                written.append(match.group())
            number = names.index(name) + 1
        if names and positional:
            raise PlaceholderError("%s and %(name)s cannot be used in the same query")
        pieces.append((match.start(), match.end(), f"${number}"))
    return _replace(sql, pieces, written, names if names else None)


def convert_colons(sql: str, tokens: Sequence[Token]) -> Converted:
    """Convert ``:name``, leaving strings, comments, quoted names and ``::`` casts alone."""
    names: list[str] = []
    pieces = []
    for token in tokens:
        if token.kind == "colon":
            if token.text not in names:
                names.append(token.text)
            pieces.append((token.start, token.start + len(token.text), f"${names.index(token.text) + 1}"))
    return _replace(sql, pieces, names, [n[1:] for n in names])


# --- the sqlvouch helpers ---

SAME_NAME = 'two result columns have the same name, "{0}", so one would be lost. Rename one, such as AS {0}_2'


def first_repeated(names: Sequence[str]) -> Optional[str]:
    return next((name for i, name in enumerate(names) if name in names[:i]), None)


def columns_mismatch(
    class_name: str, columns: Sequence[str], accepted: Collection[str], required: Collection[str]
) -> Optional[str]:
    missing = [r for r in required if r not in columns]
    extra = [c for c in columns if c not in accepted]
    problems = []
    if missing:
        problems.append(f"the query does not give {' and '.join(missing)}, which {class_name} needs")
    if extra:
        problems.append(f"{class_name} has no field for {' and '.join(extra)}")
    return ", and ".join(problems) if problems else None


def mistake_in_helper_call(tokens: Sequence[Token], passed: Optional[Collection[str]]) -> Optional[tuple[str, str]]:
    """A code and a message if the values do not fit the query. ``passed=None``: the values are not visible."""
    for token in tokens:
        if token.kind in ("percent", "dollar"):
            name = token.text[2:-2] if token.text.startswith("%(") else "name"
            return "bad-placeholder", f"write :{name} instead of {token.text} in the sqlvouch helpers"
    names = list(dict.fromkeys(t.text[1:] for t in tokens if t.kind == "colon"))
    if "returns" in names:
        return "reserved-name", "a value cannot be called :returns, because returns= has its own meaning. Please rename it"
    if passed is None:
        return None
    missing = [f":{n}" for n in names if n not in passed]
    extra = [n for n in passed if n not in names]
    problems = []
    if missing:
        problems.append(f"a value is missing for {' and '.join(missing)}")
    if extra:
        problems.append(f"the query does not use {' and '.join(extra)}")
    return ("wrong-value-name", ", and ".join(problems)) if problems else None


def for_psycopg(sql: str, tokens: Sequence[Token]) -> str:
    """Turn ``:name`` into ``%(name)s``. psycopg wants ``%%`` for a plain ``%``, but only if there are values."""
    out = []
    last = 0
    for token in tokens:
        if token.kind == "colon":
            out += [sql[last : token.start].replace("%", "%%"), f"%({token.text[1:]})s"]
            last = token.start + len(token.text)
    return "".join([*out, sql[last:].replace("%", "%%")]) if out else sql


def _replace(
    sql: str, pieces: Sequence[tuple[int, int, str]], written: Sequence[str], names: Optional[Sequence[str]]
) -> Converted:
    out: list[str] = []
    origins: list[int] = []
    last = 0
    for start, end, new in [*pieces, (len(sql), len(sql), "")]:
        out += [sql[last:start], new]
        origins += [*range(last, start), *([start] * len(new))]
        last = end
    return Converted("".join(out), origins, tuple(written), None if names is None else tuple(names))


def highest_dollar(tokens: Sequence[Token]) -> int:
    return max((int(t.text[1:]) for t in tokens if t.kind == "dollar"), default=0)
