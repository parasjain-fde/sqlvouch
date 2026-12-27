"""Can a result column be empty (NULL)? Answered from the query text and PostgreSQL's catalogue.

``never`` and ``can`` are only said when sure. A query is only read closely when it is a plain SELECT from
ordinary tables with INNER, CROSS and LEFT joins. Everything unusual ends in ``unknown``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from sqlvouch.sqltext import Token, name_at

Emptiness = Literal["never", "can", "unknown"]
Ask = Callable[[str, tuple[object, ...]], list[tuple[Any, ...]]]

_JOIN_WORDS = ("JOIN", "LEFT", "RIGHT", "FULL", "INNER", "CROSS", "NATURAL")
_CLAUSES = ("WHERE", "GROUP", "HAVING", "WINDOW", "ORDER", "LIMIT", "OFFSET", "FETCH", "FOR")
_SET_OPERATIONS = ("UNION", "INTERSECT", "EXCEPT")
# Words that may stand before "(" in a condition. Any other function could look at the column itself.
_HARMLESS_CALLS = set(
    "AND OR NOT IN ANY ALL SOME LIKE ILIKE BETWEEN IS WHEN THEN ELSE LOWER UPPER LENGTH ABS NOW COALESCE DATE_TRUNC".split()
)
_WHOLE_NUMBER_TYPES = ("INT", "INTEGER", "BIGINT", "SMALLINT", "INT2", "INT4", "INT8")
_SYSTEM_COLUMNS = {"ctid", "tableoid", "xmin", "xmax", "cmin", "cmax"}

_COLUMN = """
SELECT c.relkind::text, a.attname, a.attnotnull,
  EXISTS (SELECT 1 FROM pg_inherits WHERE inhparent = c.oid),
  EXISTS (SELECT 1 FROM pg_constraint n WHERE n.conrelid = c.oid AND n.contype = 'n' AND NOT n.convalidated
          AND a.attnum = ANY(n.conkey)),
  a.attgenerated <> '' OR a.attidentity <> '' OR t.typtype = 'd' OR c.relrowsecurity
  OR EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'c'
             AND (a.attnum = ANY(k.conkey) OR 0 = ANY(k.conkey) OR k.conkey IS NULL))
  OR EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid = c.oid AND NOT g.tgisinternal AND g.tgtype & 2 = 2)
FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid JOIN pg_type t ON t.oid = a.atttypid
WHERE c.oid = %s AND a.attnum = %s"""

# How the tables point to each other. depth 1: a direct foreign key.
_LINKS = """
WITH RECURSIVE link AS (
  SELECT conrelid AS start, confrelid AS target, conkey, 1 AS depth FROM pg_constraint
  WHERE contype = 'f' AND conrelid = ANY(%s::oid[])
  UNION
  SELECT l.start, f.confrelid, NULL, l.depth + 1 FROM link l JOIN pg_constraint f ON f.conrelid = l.target
  WHERE f.contype = 'f' AND l.depth < 8
)
SELECT start, conkey, depth FROM link WHERE target = %s"""


@dataclass
class _Table:
    parts: tuple[str, ...]
    alias: str
    joined_left: bool
    """On the right side of a LEFT JOIN, so its columns are empty when nothing matches."""
    condition: list[Token] = field(default_factory=list)
    """For a LEFT JOIN: what comes after ON or USING."""
    number: int = 0
    names: frozenset[str] = frozenset()


@dataclass
class _Plain:
    """A plain SELECT."""

    tables: list[_Table]
    filters: list[list[Token]]
    """The conditions that can remove rows: WHERE, HAVING and inner joins. Not those of a LEFT JOIN."""
    own_filters: list[list[Token]] = field(default_factory=list)
    """The same, without the ones added for filters on a LEFT JOIN table."""
    trusted: bool = True
    """False if the conditions have something that is not understood here."""


class EmptinessCheck:
    def __init__(self, tokens: Sequence[Token], ask: Ask) -> None:
        self.tokens = tokens
        self.ask = ask
        self.items = _select_items(tokens)
        self.may_add_empty = _may_add_empty(tokens)
        self.groups = any(t.is_word("ROLLUP", "CUBE", "GROUPING") for t in tokens)
        self.plain = self._look_up(_read_plain(tokens))
        self._add_indirect_filters()

    def column(self, index: int, count: int, table: int, number: int) -> Emptiness:
        """``table`` and ``number``: where the column comes from, or 0 if it is calculated."""
        if not table:
            fixed = self.items is not None and len(self.items) == count and _never_empty(self.items[index])
            return "never" if fixed else "unknown"
        if self.groups:
            return "unknown"
        if self.plain is None:
            return "never" if not self.may_add_empty and self._is_required(table, number) else "unknown"
        same = [t for t in self.plain.tables if t.number == table]
        if len(same) == 1:
            return self._in_table(same[0], number, 0)
        safe = same and not any(t.joined_left for t in same) and self._is_required(table, number)
        return "never" if safe else "unknown"

    def _look_up(self, plain: Optional[_Plain]) -> Optional[_Plain]:
        for table in plain.tables if plain else []:
            quoted = ".".join('"' + p.replace('"', '""') + '"' for p in table.parts)
            found = self.ask(
                "SELECT c.oid, ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid = c.oid AND NOT attisdropped)"
                " FROM pg_class c WHERE c.oid = to_regclass(%s) AND c.relkind IN ('r', 'p')",
                (quoted,),
            )
            if not found:
                return None  # a view, for example, which can leave out rows
            table.number, names = found[0]
            table.names = frozenset(names) | _SYSTEM_COLUMNS
        return plain

    def _add_indirect_filters(self) -> None:
        """A filter on a LEFT JOIN table also removes the rows that did not match, so its ON becomes a filter."""
        if self.plain is None:
            return
        self.plain.own_filters = list(self.plain.filters)
        waiting = [t for t in self.plain.tables if t.joined_left]
        while True:
            used = [t for t in waiting if self._mentions(t, None)]
            if not used:
                return
            waiting = [t for t in waiting if t not in used]
            for table in used:
                self.plain.filters.append(table.condition)
                self.plain.trusted = self.plain.trusted and _understood(table.condition)

    def _is_required(self, table: int, number: int) -> bool:
        kind, _, not_null, has_children, not_validated, _ = self.ask(_COLUMN, (table, number))[0]
        # A child table may drop NOT NULL. Partitions cannot.
        return bool(not_null and not not_validated and (kind == "p" or (kind == "r" and not has_children)))

    def _in_table(self, table: _Table, number: int, steps: int) -> Emptiness:
        assert self.plain is not None
        if table.joined_left:
            if self._mentions(table, None) or self._finds_nothing() or not self._may_not_match(table, steps):
                return "unknown"
            return "can"
        if self._is_required(table.number, number):
            return "never"
        kind, name, not_null, has_children, _, ruled_out = self.ask(_COLUMN, (table.number, number))[0]
        if kind != "r" or not_null or has_children or ruled_out or self._mentions(table, name) or self._finds_nothing():
            return "unknown"
        return "can"

    def _finds_nothing(self) -> bool:
        """Could the filters contradict each other, so that the query gives no rows at all?

        Such as ``id IS NULL`` on a required column, or on a column that an inner join also uses.
        """
        assert self.plain is not None
        for tokens in self.plain.own_filters:
            for i in range(1, len(tokens) - 1):
                if not (tokens[i].is_word("IS") and tokens[i + 1].is_word("NULL")):
                    continue
                column = tokens[i - 1].name
                rest = [[t for t in f if t is not tokens[i - 1]] for f in self.plain.own_filters]
                for table in self.plain.tables:
                    if column not in table.names:
                        continue
                    if not table.joined_left and self._required_name(table, column):
                        return True
                    if self._mentions(table, None if table.joined_left else column, rest):
                        return True
        return False

    def _required_name(self, table: _Table, column: str) -> bool:
        return bool(
            self.ask(
                "SELECT 1 FROM pg_attribute WHERE attrelid = %s AND attname = %s AND (attnotnull OR attnum < 0)",
                (table.number, column),
            )
        )

    def _may_not_match(self, table: _Table, steps: int) -> bool:
        """False if a foreign key may promise that the LEFT JOIN always finds a row."""
        assert self.plain is not None
        others = [t for t in self.plain.tables if t is not table]
        for start, columns, depth in self.ask(_LINKS, ([t.number for t in others], table.number)):
            if depth > 1 or steps > 5:
                return False
            for other in others:
                if other.number == start and not any(self._in_table(other, c, steps + 1) == "can" for c in columns):
                    return False
        return True

    def _mentions(
        self, table: _Table, column: Optional[str], filters: Optional[Sequence[Sequence[Token]]] = None
    ) -> bool:
        """Could a filter look at this column? ``None``: at any column of the table."""
        assert self.plain is not None
        if not self.plain.trusted:
            return True
        for tokens in self.plain.filters if filters is None else filters:
            for i, token in enumerate(tokens):
                if token.kind not in ("word", "quoted") or (i > 0 and tokens[i - 1].text == "."):
                    continue
                name = name_at(tokens, token.start)
                if len(name) == 1:
                    if name[0] == table.alias or (name[0] in table.names if column is None else name[0] == column):
                        return True
                elif name[-1] == column if column is not None else table.alias in name[:-1]:
                    return True
        return False


def _may_add_empty(tokens: Sequence[Token]) -> bool:
    """Is there anything that can put NULL into a NOT NULL column?"""
    if tokens and tokens[0].is_word("MERGE"):
        return True
    returning = any(t.is_word("RETURNING") for t in tokens)
    for i, token in enumerate(tokens):
        if token.is_word("LEFT", "RIGHT", "FULL") and _starts_join(tokens, i):
            return True
        if token.is_word("MERGE", *_SET_OPERATIONS) or (returning and token.is_word("OLD", "NEW")):
            return True
    return False


def _starts_join(tokens: Sequence[Token], i: int) -> bool:
    return i + 1 < len(tokens) and tokens[i + 1].is_word("JOIN", "OUTER")


def _is_keyword(tokens: Sequence[Token], i: int, *words: str) -> bool:
    """At the outer level, and not used as a name, as in ``t.limit`` or ``AS limit``."""
    if tokens[i].depth or not tokens[i].is_word(*words):
        return False
    return i == 0 or not (tokens[i - 1].text == "." or tokens[i - 1].is_word("AS"))


def _find_from(tokens: Sequence[Token]) -> Optional[int]:
    for i in range(len(tokens)):
        if _is_keyword(tokens, i, "FROM") and not tokens[i - 1].is_word("DISTINCT"):  # IS DISTINCT FROM
            return i
    return None


def _select_items(tokens: Sequence[Token]) -> Optional[list[list[Token]]]:
    """The parts between SELECT and FROM. ``None`` if they do not match the result columns one to one."""
    if not tokens or not tokens[0].is_word("SELECT"):
        return None
    if any(_is_keyword(tokens, i, *_SET_OPERATIONS) for i in range(len(tokens))):
        return None
    end = _find_from(tokens)
    if end is None:
        end = next((i for i in range(1, len(tokens)) if _is_keyword(tokens, i, *_CLAUSES) or tokens[i].text == ";"), len(tokens))  # fmt: skip
    start = 2 if len(tokens) > 1 and tokens[1].is_word("ALL", "DISTINCT") else 1
    if start < len(tokens) and tokens[start].is_word("ON"):
        return None
    items: list[list[Token]] = [[]]
    for token in tokens[start:end]:
        if token.text == "," and token.depth == 0:
            items.append([])
        else:
            items[-1].append(token)
    return None if any(not item or item[-1].text == "*" for item in items) else items


def _never_empty(item: Sequence[Token]) -> bool:
    """``count(...)``, or ``coalesce(..., 0)`` that ends in a plain number or text."""
    if len(item) < 3 or not item[0].is_word("COUNT", "COALESCE") or item[1].text != "(":
        return False
    end = _closing(item, 1)
    if end is None:
        return False
    if item[0].is_word("COALESCE"):
        last = item[end - 1]
        plain = last.kind == "string" or (last.kind == "symbol" and last.text[0].isdigit())
        if not plain or item[end - 2].text != "," or item[end - 2].depth != last.depth:
            return False
    i = end + 1
    if item[0].is_word("COUNT"):
        while i + 1 < len(item) and item[i].is_word("FILTER", "OVER"):
            after = _closing(item, i + 1) if item[i + 1].text == "(" else i + 1
            if after is None:
                return False
            i = after + 1
        if i + 1 < len(item) and item[i].text == "::" and item[i + 1].is_word(*_WHOLE_NUMBER_TYPES):
            i += 2
    rest = item[i:]
    if rest and rest[0].is_word("AS"):
        rest = rest[1:]
    return not rest or (len(rest) == 1 and rest[0].kind in ("word", "quoted"))


def _closing(tokens: Sequence[Token], start: int) -> Optional[int]:
    return next((i for i in range(start + 1, len(tokens)) if tokens[i].text == ")" and tokens[i].depth == tokens[start].depth), None)  # fmt: skip


def _read_plain(tokens: Sequence[Token]) -> Optional[_Plain]:
    """Read a plain SELECT, or return ``None`` for anything else."""
    tokens = [t for t in tokens if t.text != ";"]
    if not tokens or not tokens[0].is_word("SELECT"):
        return None
    if any(_is_keyword(tokens, i, "INTO", *_SET_OPERATIONS) for i in range(len(tokens))):
        return None
    start = _find_from(tokens)
    if start is None:
        return None
    cuts = [i for i in range(start + 1, len(tokens)) if _is_keyword(tokens, i, *_CLAUSES)]
    ends = [*cuts[1:], len(tokens)]
    plain = _read_tables(tokens[start + 1 : cuts[0] if cuts else len(tokens)])
    if plain is None:
        return None
    for cut, end in zip(cuts, ends):
        part = tokens[cut + 1 : end]
        if tokens[cut].is_word("WHERE", "HAVING"):
            plain.filters.append(part)
        elif tokens[cut].is_word("LIMIT", "FETCH") and any(t.text.strip("0") == "" for t in part):
            plain.trusted = False
    plain.trusted = plain.trusted and all(_understood(f) for f in plain.filters)
    return plain


def _understood(condition: Sequence[Token]) -> bool:
    """False for subqueries, unknown functions, and conditions that never look at a column, such as ``1 = 0``."""
    for i, token in enumerate(condition):
        if token.is_word("SELECT", "WITH", "VALUES", "TABLE", "FALSE", "NULL") and not (
            token.is_word("NULL") and i > 0 and condition[i - 1].is_word("IS", "NOT")
        ):
            return False
        if token.text == "(" and i > 0 and condition[i - 1].kind in ("word", "quoted"):
            if condition[i - 1].kind == "quoted" or condition[i - 1].text.upper() not in _HARMLESS_CALLS:
                return False
        fixed = [t.kind == "string" or t.text[0].isdigit() for t in condition[i - 1 : i + 2]] if i > 0 else []
        if len(fixed) == 3 and fixed[0] and fixed[2] and token.kind == "symbol" and token.text in "=<>":
            return False
    return True


def _read_tables(tokens: Sequence[Token]) -> Optional[_Plain]:
    plain = _Plain([], [])
    i = 0
    kind = ","
    while True:
        name = name_at(tokens, tokens[i].start) if i < len(tokens) else ()
        if not name or tokens[i].is_word("ONLY", "LATERAL", *_JOIN_WORDS):
            return None
        i += 2 * len(name) - 1
        alias = name[-1]
        if i < len(tokens) and tokens[i].is_word("AS"):
            i += 1
        if i < len(tokens) and (
            tokens[i].kind == "quoted" or (tokens[i].kind == "word" and not tokens[i].is_word("ON", "USING", "TABLESAMPLE", *_JOIN_WORDS))
        ):  # fmt: skip
            alias = tokens[i].name
            i += 1
        plain.tables.append(_Table(name, alias, kind == "LEFT"))
        if kind in ("LEFT", "JOIN"):
            if i >= len(tokens) or not tokens[i].is_word("ON", "USING"):
                return None
            end = next((n for n in range(i + 1, len(tokens)) if _ends_condition(tokens, n)), len(tokens))
            if kind == "JOIN":
                plain.filters.append(list(tokens[i + 1 : end]))
            else:
                plain.tables[-1].condition = list(tokens[i + 1 : end])
            i = end
        if i >= len(tokens):
            return plain
        words = []
        while i < len(tokens) and tokens[i].is_word(*_JOIN_WORDS, "OUTER"):
            words.append(tokens[i].text.upper())
            i += 1
        if not words and tokens[i].text == ",":
            kind = ","
            i += 1
        elif words in (["JOIN"], ["INNER", "JOIN"]):
            kind = "JOIN"
        elif words in (["LEFT", "JOIN"], ["LEFT", "OUTER", "JOIN"]):
            kind = "LEFT"
        elif words == ["CROSS", "JOIN"]:
            kind = ","
        else:
            return None  # RIGHT, FULL and NATURAL joins, brackets, TABLESAMPLE...


def _ends_condition(tokens: Sequence[Token], i: int) -> bool:
    if tokens[i].depth:
        return False
    if tokens[i].text == ",":
        return True
    return tokens[i].is_word(*_JOIN_WORDS) and not (i + 1 < len(tokens) and tokens[i + 1].text == "(")
