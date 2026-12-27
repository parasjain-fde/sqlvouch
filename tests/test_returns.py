"""Acceptance tests for Level 3: `returns=`."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import InitVar, dataclass, field
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

import psycopg
import pytest

import databases as db
from conftest import Project, Report
from sqlvouch import ResultError, fetch_all, fetch_one
from sqlvouch.checker import check_call
from sqlvouch.postgres import Postgres
from sqlvouch.resulttypes import ResultTypes
from sqlvouch.scanner import scan_source

IMPORTS = """from __future__ import annotations
import datetime as dt
from dataclasses import InitVar, KW_ONLY, dataclass, field
from decimal import Decimal
from typing import Any, ClassVar, Optional, Union
from uuid import UUID
from sqlvouch import fetch_all, fetch_one
"""


def dataclass_code(query: str, fields: str, helper: str = "fetch_all") -> str:
    body = "".join(f"    {part.strip()}\n" for part in fields.split(";"))
    return f"{IMPORTS}\n@dataclass\nclass Row:\n{body}\ndef get(conn):\n    return {helper}(conn, {query!r}, returns=Row)\n"


def check_returns(project: Project, query: str, fields: str, helper: str = "fetch_all") -> Report:
    """Check a query whose result is declared as a dataclass with these fields."""
    return project.check(dataclass_code(query, fields, helper))


def check_class(project: Project, class_code: str, query: str = "SELECT id, name FROM users") -> Report:
    """Check a query against a class called Row, written out in full."""
    return project.check(f"{IMPORTS}\n{class_code}\ndef get(conn):\n    return fetch_all(conn, {query!r}, returns=Row)\n")


# --- from the brief ----------------------------------------------------------


def test_matching_dataclass_passes(project: Project) -> None:
    report = check_returns(project, "SELECT id, name, email FROM users", "id: int; name: str; email: str | None")
    assert (report.exit_code, report.only["status"]) == (0, "pass")


@pytest.mark.parametrize(
    ("query", "fields", "code"),
    [
        ("SELECT total FROM orders", "total: str", "result-type-mismatch"),
        ("SELECT total FROM orders", "total: float", "result-type-mismatch"),
        ("SELECT email FROM users", "email: str", "result-can-be-empty"),
        ("SELECT id, email FROM users WHERE id = 5 ORDER BY email", "id: int; email: str", "result-can-be-empty"),
        (
            "SELECT u.id, o.user_id FROM users u LEFT JOIN orders o ON o.user_id = u.id",
            "id: int; user_id: int",
            "result-can-be-empty",
        ),
        ("SELECT id, name FROM users", "id: int; email: str", "result-columns-mismatch"),
        ("SELECT id, name FROM users", "id: int", "result-columns-mismatch"),
        ("SELECT id FROM users", "id: int; name: str", "result-columns-mismatch"),
    ],
)
def test_wrong_dataclass_fails(project: Project, query: str, fields: str, code: str) -> None:
    report = check_returns(project, query, fields)
    assert (report.exit_code, report.codes()) == (1, [code]), report.text


def test_enum_result_is_type_unchecked(empty_project: Project, login: dict[str, Any]) -> None:
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url("sv_night_ward", **login))
    report = check_returns(empty_project, "SELECT triage FROM admission", "triage: str")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["type-unchecked"])


def test_count_is_never_empty(project: Project) -> None:
    report = project.check(
        "from sqlvouch import fetch_one\n\n"
        "def get(conn):\n    return fetch_one(conn, 'SELECT count(*) FROM users', returns=int)\n"
    )
    assert (report.exit_code, report.only["status"]) == (0, "pass")


# --- filters on a nullable column: never an error -------------------------------


@pytest.mark.parametrize(
    "rest",
    [
        "WHERE u.email IS NOT NULL",
        "WHERE email = 'a'",
        "WHERE email LIKE 'a%'",
        "WHERE u.email > 'a'",
        "WHERE email IN ('a', 'b')",
        "WHERE u.id = 1 AND lower(u.email) = 'a'",
        "JOIN users x ON x.email = u.email",
        "JOIN users x USING (email)",
        "NATURAL JOIN orders o",
        "WHERE u IS NOT NULL",
        "WHERE u.* IS NOT NULL",
        "WHERE EXISTS (SELECT 1 FROM users x WHERE x.email = u.email)",
        "WHERE id IN (SELECT id FROM users WHERE email > '')",
        "GROUP BY u.email HAVING count(u.email) > 0",
        "WHERE false",
        "LIMIT 0",
    ],
)
def test_filtered_nullable_column_is_partly_checked(project: Project, rest: str) -> None:
    column = "email" if "USING" in rest or "NATURAL" in rest else "u.email"
    report = check_returns(project, f"SELECT {column} FROM users u {rest}", "email: str")
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["emptiness-unknown"]), rest


# --- single values --------------------------------------------------------------


@pytest.mark.parametrize(
    ("helper", "query", "returns", "codes"),
    [
        ("fetch_one", "SELECT email FROM users WHERE id = 1", "str", []),  # None is part of the declared type
        ("fetch_all", "SELECT email FROM users", "str", ["result-can-be-empty"]),
        ("fetch_all", "SELECT name FROM users", "str", []),
        ("fetch_one", "SELECT total FROM orders", "int", ["result-type-mismatch"]),
        ("fetch_one", "SELECT total FROM orders", "Decimal", []),
        ("fetch_one", "SELECT id, name FROM users", "int", ["result-columns-mismatch"]),
        ("fetch_one", "SELECT id FROM users", "None", []),
        ("fetch_one", "SELECT id FROM users", "dict", ["bad-returns"]),
        ("fetch_one", "SELECT id FROM users", "list[int]", ["bad-returns"]),
        ("fetch_one", "SELECT id FROM users", "Optional[int]", ["bad-returns"]),
        ("fetch_one", "SELECT id FROM users", "something()", ["returns-not-visible"]),
        ("fetch_one", "SELECT id FROM users", "MODELS['a']", ["returns-not-visible"]),
    ],
)
def test_single_values(project: Project, helper: str, query: str, returns: str, codes: list[str]) -> None:
    report = project.check(f"{IMPORTS}\ndef get(conn):\n    {helper}(conn, {query!r}, returns={returns})\n")
    assert report.codes() == codes, report.text


@pytest.mark.parametrize(
    ("query", "returns", "message"),
    [
        ("SELECT total FROM orders", "float", 'column "total" arrives as Decimal (numeric), but returns= expects float'),
        ("SELECT name FROM users", "int", 'column "name" arrives as str (text), but returns= expects int'),
        ("SELECT id FROM users", "str", 'column "id" arrives as int (integer), but returns= expects str'),
        ("SELECT email FROM users", "str", 'column "email" can be empty, but returns=str does not allow None'),
    ],
)
def test_wording_for_single_values(project: Project, query: str, returns: str, message: str) -> None:
    report = project.check(f"{IMPORTS}\ndef get(conn):\n    fetch_all(conn, {query!r}, returns={returns})\n")
    assert [f["message"] for f in report.only["findings"]] == [message]


def test_wording_for_a_dataclass_field(project: Project) -> None:
    report = check_returns(project, "SELECT total FROM orders", "total: float")
    message = 'column "total" arrives as Decimal (numeric), but Row.total is float'
    assert [f["message"] for f in report.only["findings"]] == [message]


# --- which dataclasses can be read ------------------------------------------------


@pytest.mark.parametrize(
    "code",
    [
        "@dataclass(frozen=True, order=True)\nclass Row:\n    'Text.'\n    name: str\n    id: int\n",
        "@dataclass\nclass Row:\n    id: int\n    name: str\n    note: str = ''\n    tags: list = field(default_factory=list)\n",
        "@dataclass\nclass Row:\n    LIMIT: ClassVar[int] = 5\n    kind = 'x'\n    id: int\n    _: KW_ONLY\n    name: str\n"
        "    def label(self) -> str:\n        return self.name\n    @property\n    def upper(self) -> str:\n        return ''\n",
        "@dataclass\nclass Base:\n    id: int\n\n@dataclass\nclass Row(Base):\n    name: str\n",
        "@dataclass\nclass Row:\n    id: 'int'\n    name: Any\n",
    ],
    ids=["options and order", "defaults", "not fields", "plain base", "quoted and any"],
)
def test_readable_dataclass_passes(project: Project, code: str) -> None:
    report = check_class(project, code)
    assert (report.codes(), report.only["status"]) == ([], "pass"), report.text


@pytest.mark.parametrize(
    "code",
    [
        "@dataclass\nclass Row:\n    id: int\n    name: str\n    x: int = field(init=False)\n",
        "@dataclass\nclass Row:\n    id: int\n    name: str\n    x: InitVar[int]\n",
        "@dataclass\nclass Row:\n    id: str\n    name: int\n    def __post_init__(self):\n        self.id = str(self.id)\n",
        "@dataclass\nclass Row:\n    x: int\n    def __init__(self, id, name):\n        pass\n",
        "@dataclass(init=False)\nclass Row:\n    x: int\n",
        "from shop import Base\n@dataclass\nclass Row(Base):\n    id: int\n",
        "@dataclass\nclass Row(metaclass=Meta):\n    id: int\n",
        "@other\n@dataclass\nclass Row:\n    id: int\n",
        "from pydantic.dataclasses import dataclass\n@dataclass\nclass Row:\n    id: int\n",
        "@dataclass\nclass Row:\n    id: int\n    name: str\n    x: int = my_field()\n",
        "@dataclass\nclass Row:\n    id: int\n    if True:\n        name: str\n",
        "@dataclass\nclass Row:\n    id: int\n@dataclass\nclass Row:\n    name: str\n",
        "class Base:\n    pass\nclass Row(Base):\n    id: int\n",
        "from shop import Row\n",
    ],
    ids=[
        "init=False", "InitVar", "post_init", "own init", "no init", "unknown base", "metaclass", "decorator",
        "other dataclass", "unknown field()", "if", "defined twice", "plain class with base", "not in the project",
    ],
)  # fmt: skip
def test_unreadable_dataclass_is_partly_checked(project: Project, code: str) -> None:
    report = check_class(project, code)
    assert (report.exit_code, report.only["status"], report.codes()) == (0, "partial", ["returns-not-visible"])


def test_class_that_is_not_a_dataclass_is_an_error(project: Project) -> None:
    assert check_class(project, "class Row:\n    id: int\n").codes() == ["bad-returns"]


def test_field_with_an_unknown_type_is_type_unchecked(project: Project) -> None:
    code = "from shop import UserId\n@dataclass\nclass Row:\n    id: UserId\n    name: str\n"
    report = check_class(project, code)
    assert (report.only["status"], report.codes()) == ("partial", ["type-unchecked"])


MODEL = "from __future__ import annotations\nfrom dataclasses import dataclass\n\n@dataclass\nclass User:\n    id: int\n    name: int\n"
USE = "\nfrom sqlvouch import fetch_all\ndef get(conn):\n    fetch_all(conn, 'SELECT id, name FROM users', returns={})\n"


@pytest.mark.parametrize(
    ("where", "app", "statement", "returns"),
    [
        ("models.py", "app.py", "from models import User", "User"),
        ("models.py", "app.py", "from models import User as U", "U"),
        ("models.py", "app.py", "import models", "models.User"),
        ("shop/models.py", "app.py", "import shop.models", "shop.models.User"),
        ("shop/models.py", "app.py", "from shop import models", "models.User"),
        ("shop/models.py", "shop/app.py", "from .models import User", "User"),
        ("shop/models.py", "shop/app.py", "from . import models", "models.User"),
        ("shop/models.py", "shop/web/app.py", "from ..models import User", "User"),
        ("shop/models/__init__.py", "app.py", "from shop.models import User", "User"),
        ("src/shop/models.py", "src/shop/app.py", "from shop.models import User", "User"),
        ("models.py", "app.py", "from models import *", "User"),
    ],
)
def test_dataclass_in_another_file_is_read(
    project: Project, where: str, app: str, statement: str, returns: str
) -> None:
    project.write(MODEL + "\nraise SystemExit('this file must never run')\n", where)
    project.write(statement + USE.format(returns), app)
    report = project.check_folder()
    assert report.codes() == ["result-type-mismatch"], report.text


def test_dataclass_passed_on_by_another_file_is_read(project: Project) -> None:
    project.write("from .user import User\n", "models/__init__.py")
    project.write(MODEL, "models/user.py")
    project.write("from models import User" + USE.format("User"))
    assert project.check_folder().codes() == ["result-type-mismatch"]


def test_two_files_that_fit_an_import_are_not_guessed(project: Project) -> None:
    project.write(MODEL, "models.py")
    project.write(MODEL, "src/models.py")
    project.write("from models import User" + USE.format("User"))
    assert project.check_folder().codes() == ["returns-not-visible"]


def test_dataclasses_that_import_each_other_do_not_hang(project: Project) -> None:
    project.write("from b import User\n", "a.py")
    project.write("from a import User\n", "b.py")
    project.write("from a import User" + USE.format("User"))
    assert project.check_folder().codes() == ["returns-not-visible"]


# --- dict values ------------------------------------------------------------------


@pytest.mark.parametrize("hint", ["dict", "dict[str, Any]", "dict | None", "list[dict]", "Optional[dict]"])
def test_dict_value_gets_a_warning(project: Project, hint: str) -> None:
    query = "SELECT id FROM users WHERE '{}'::jsonb @> :a"
    code = f"{IMPORTS}\ndef get(conn, a: {hint}):\n    return fetch_all(conn, {query!r}, a=a)\n"
    report = project.check(code)
    assert (report.exit_code, report.only["status"]) == (0, "partial")
    assert "needs-jsonb" in report.codes() and "Jsonb(" in report.text
    plain = project.check(f"import psycopg\ndef f(conn):\n    conn.execute('SELECT %s::jsonb', ({{'a': 1}},))\n")
    assert plain.codes() == ["needs-jsonb"]


# --- the helpers ------------------------------------------------------------------


@dataclass
class User:
    id: int
    name: str


@dataclass
class WithEmail:
    id: int
    email: str
    note: str = "-"


@dataclass
class MaybeEmail:
    id: int
    email: Optional[str]


@dataclass
class NewStyle:
    """On Python 3.9 this hint cannot be read at runtime."""

    id: int
    email: str | None


@dataclass
class Broken:
    id: NotDefinedAnywhere  # type: ignore[name-defined]  # noqa: F821
    email: str


@dataclass
class Computed:
    id: int
    double: int = field(init=False)
    name: InitVar[str] = ""

    def __post_init__(self, name: str) -> None:
        self.double = self.id * 2


@pytest.fixture
def conn(limited_password: str) -> Iterator[psycopg.Connection[Any]]:
    with db.connect(db.TEST_DB) as connection:
        yield connection
        connection.rollback()


def test_results_arrive_in_the_declared_type(login: dict[str, Any]) -> None:
    with db.connect(db.TEST_DB, **login) as conn:
        assert fetch_one(conn, "SELECT id, name FROM users WHERE id = :id", returns=User, id=1) == User(1, "Asha")
        assert fetch_one(conn, "SELECT count(*) FROM users", returns=int) == 3


def test_every_kind_of_result(conn: psycopg.Connection[Any]) -> None:
    assert fetch_all(conn, "SELECT name, id FROM users WHERE id < 3 ORDER BY id", returns=User) == [
        User(1, "Asha"),
        User(2, "Ravi"),
    ]
    assert fetch_all(conn, "SELECT id FROM users ORDER BY id", returns=int) == [1, 2, 3]
    assert fetch_one(conn, "SELECT id, name FROM users WHERE id = 99", returns=User) is None
    assert fetch_one(conn, "SELECT email FROM users WHERE id = 2", returns=str) is None
    assert fetch_one(conn, "SELECT id, name FROM users WHERE id = 1", returns=Computed) == Computed(1)
    assert fetch_one(conn, "SELECT id, email FROM users WHERE id = 1", returns=WithEmail) == WithEmail(1, "asha@example.com")


@pytest.mark.parametrize("returns", [dict, list, object, 5, "User", Optional[int], Report(0, [], [], 0, "")])
def test_wrong_returns_is_found_before_sending(conn: psycopg.Connection[Any], returns: Any) -> None:
    with pytest.raises(TypeError, match="returns"):
        fetch_one(conn, "SELECT id FROM users", returns=returns)
    assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


@pytest.mark.parametrize(
    ("query", "returns", "words"),
    [
        ("SELECT id FROM users", User, ["name", "User"]),
        ("SELECT id, name, email FROM users", User, ["email", "User"]),
        ("SELECT id, name FROM users", int, ["one column", "2"]),
        ("UPDATE users SET name = 'x' RETURNING id, email", WithEmail, ["WithEmail.email", "None", "already run"]),
        ("SELECT id, email FROM users", Broken, ["Broken.email"]),
        ("SELECT email FROM users", str, ["None", "str"]),
    ],
)
def test_wrong_result_names_the_problem(
    conn: psycopg.Connection[Any], query: str, returns: Any, words: list[str]
) -> None:
    with pytest.raises(ResultError) as error:
        fetch_all(conn, query, returns=returns)
    assert all(word in str(error.value) for word in words), error.value


def test_none_is_accepted_where_the_type_allows_it(conn: psycopg.Connection[Any]) -> None:
    query = "SELECT id, email FROM users WHERE id = 2"
    assert fetch_one(conn, query, returns=MaybeEmail) == MaybeEmail(2, None)
    assert fetch_one(conn, query, returns=NewStyle) == NewStyle(2, None)  # also where the hint cannot be read


def test_hint_that_cannot_be_read_is_not_guessed(conn: psycopg.Connection[Any]) -> None:
    result = fetch_one(conn, "SELECT NULL::int AS id, 'x' AS email", returns=Broken)
    assert result is not None and result.id is None


# --- comparing with what really comes back -------------------------------------------

# parent.code: nullable. child.parent_id: required foreign key. child.other_id: nullable foreign key.
SCHEMA = """
DROP SCHEMA IF EXISTS empties CASCADE; CREATE SCHEMA empties; SET search_path = empties;
CREATE TABLE parent (id int PRIMARY KEY, code text, size int, name text NOT NULL);
CREATE TABLE child (cid int PRIMARY KEY, parent_id int NOT NULL REFERENCES parent, other_id int REFERENCES parent, note text);
CREATE TABLE guarded (gid int PRIMARY KEY, label text CHECK (label IS NOT NULL), code text);
CREATE TABLE family (fid int PRIMARY KEY, must int NOT NULL);
CREATE TABLE family_child () INHERITS (family);
CREATE TABLE filled (tid int PRIMARY KEY, stamp text, made text GENERATED ALWAYS AS ('x') STORED);
CREATE FUNCTION fill() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN NEW.stamp = 'x'; RETURN NEW; END $$;
CREATE TRIGGER fill BEFORE INSERT ON filled FOR EACH ROW EXECUTE FUNCTION fill();
CREATE FUNCTION has_code(int) RETURNS boolean LANGUAGE sql AS 'SELECT code IS NOT NULL FROM empties.parent WHERE id = $1';
CREATE VIEW coded AS SELECT id, code, name FROM parent WHERE code IS NOT NULL;
CREATE VIEW outer_view AS SELECT p.id, c.cid FROM parent p LEFT JOIN child c ON c.parent_id = p.id;
INSERT INTO guarded SELECT n, 'x', CASE n % 2 WHEN 0 THEN 'a' END FROM generate_series(1, 150) n;
INSERT INTO family VALUES (1, 1); INSERT INTO family_child VALUES (2, 2);
INSERT INTO filled VALUES (1, NULL);
"""

# Every mix of empty and filled values. Parents 4 and 10 to 18 have no children. The two sets differ in
# whether a child's note matches a parent's code, and its number a guarded row, because one set cannot show both outcomes.
ROWS = """
SET search_path = empties; TRUNCATE parent, child;
INSERT INTO parent SELECT row_number() OVER (ORDER BY n, s NULLS FIRST, c NULLS FIRST), c, s, 'n' || n
  FROM (VALUES (1), (2)) a(n), (VALUES (NULL), ('a'), ('c')) b(c), (VALUES (NULL), (1), (2)) d(s);
INSERT INTO child SELECT {} + row_number() OVER (ORDER BY o, t, p), p, o, t
  FROM unnest(ARRAY[1, 2, 3, 5, 6, 7, 8, 9]) p, (VALUES (NULL), (1), (2), (4), (5)) b(o), (VALUES (NULL), ('{}'), ('x')) d(t);
"""
ROW_SETS = [ROWS.format(0, "a"), ROWS.format(1000, "c")]

COLUMNS = {"p": ["p.id", "p.code", "p.size", "p.name"], "c": ["c.cid", "c.parent_id", "c.other_id", "c.note"]}
JOINS = [
    "parent p", "child c", "parent p, child c", "parent p CROSS JOIN child c",
    *[f"parent p {kind} JOIN child c ON {on}" for kind in ("", "LEFT", "RIGHT", "FULL", "LEFT OUTER")
      for on in ("c.parent_id = p.id", "c.other_id = p.id", "c.note = p.code")],
    *[f"child c {kind} JOIN parent p ON {on}" for kind in ("", "LEFT", "RIGHT", "FULL")
      for on in ("p.id = c.parent_id", "p.id = c.other_id")],
    "(SELECT * FROM parent) p", "(SELECT * FROM parent WHERE code IS NOT NULL) p", "coded p",
    "(parent p LEFT JOIN child c ON c.parent_id = p.id)",
    "parent p LEFT JOIN child c ON c.parent_id = p.id JOIN guarded g ON g.gid = c.cid",
    "parent p LEFT JOIN child c ON c.parent_id = p.id LEFT JOIN guarded g ON g.gid = c.cid",
    "parent p LEFT JOIN child c ON c.parent_id = p.id JOIN guarded g ON g.gid = p.id",
    "parent p JOIN coded v ON v.id = p.id",
    "guarded g LEFT JOIN child c ON c.cid = g.gid LEFT JOIN parent p ON p.id = c.parent_id",
    "guarded g LEFT JOIN child c ON c.cid = g.gid JOIN parent p ON p.id = g.gid",
]  # fmt: skip
FILTERS = {
    "p": [
        "p.code IS NOT NULL", "p.code = 'a'", "p.code LIKE '%'", "p.size > 0", "p.id > 0", "p.id IN (1, 2, 3, 4)", "p.name > ''",
        "p.code IS NOT NULL OR p.size IS NULL", "p IS NOT NULL", "has_code(p.id)", "p.id IN (SELECT id FROM coded)",
        "lower(p.name) > ''", "NOT p.id = 99", "p.id BETWEEN 1 AND 4", "p.code IS DISTINCT FROM 'zz'", "p.code IS NULL",
    ],
    "c": ["c.cid > 0", "c.note IS NOT NULL", "c.other_id > 0", "c.cid IS NOT NULL", "c.cid IS NULL"],
}  # fmt: skip
TAILS = ["", "ORDER BY 1", "LIMIT 9000", "ORDER BY 1 DESC NULLS LAST"]


def generated_queries() -> Iterator[str]:
    for source in JOINS:
        tables = [t for t, end in (("p", r"(parent|coded|\)) p\b"), ("c", r"child c\b")) if re.search(end, source)]
        columns = [c for t in tables for c in COLUMNS[t] if not ("coded p" in source and c == "p.size")]
        filters = [f for t in tables for f in FILTERS[t]]
        if "coded p" in source:
            filters = [f for f in filters if "size" not in f]
        select = ", ".join(columns)
        yield from (f"SELECT {select} FROM {source} {tail}" for tail in TAILS)
        yield f"SELECT DISTINCT {select} FROM {source}"
        for condition in filters:
            yield f"SELECT {select} FROM {source} WHERE {condition}"


HAND_WRITTEN = [
    "SELECT name, count(*) AS n FROM parent GROUP BY name",
    "SELECT name, count(*) AS n FROM parent GROUP BY ROLLUP (name)",
    "SELECT name, id, count(code) AS n FROM parent GROUP BY CUBE (name, id)",
    "SELECT name, count(*) AS n FROM parent GROUP BY GROUPING SETS ((name), ())",
    "SELECT count(*)::int AS n, count(*) FILTER (WHERE id > 99) AS m FROM parent",
    "SELECT count(*) + NULL AS n FROM parent",
    "SELECT sum(size) AS a, max(code) AS b, min(name) AS c FROM parent WHERE id > 99",
    "SELECT coalesce(code, '-') AS a, coalesce(code, NULL) AS b, coalesce(size, 0) AS c FROM parent",
    "SELECT count(*) OVER () AS n, id FROM parent",
    "SELECT name FROM parent UNION SELECT NULL",
    "SELECT name FROM parent UNION ALL SELECT NULL",
    "SELECT name FROM (SELECT name FROM parent UNION ALL SELECT code FROM parent) s",
    "SELECT count(*) AS n FROM parent UNION ALL SELECT NULL",
    "WITH x AS (SELECT id, code, name FROM parent) SELECT id, code, name FROM x",
    "WITH x AS (SELECT p.id, c.cid FROM parent p LEFT JOIN child c ON c.parent_id = p.id) SELECT id, cid FROM x",
    "SELECT id, cid FROM (SELECT p.id, c.cid FROM parent p LEFT JOIN child c ON c.parent_id = p.id) s",
    "SELECT id, cid FROM outer_view",
    "SELECT id, code FROM coded",
    "SELECT (SELECT name FROM parent WHERE id = 99) AS a",
    "SELECT p.id, s.cid FROM parent p LEFT JOIN LATERAL (SELECT cid FROM child WHERE parent_id = p.id) s ON true",
    "SELECT label, code FROM guarded",
    "SELECT stamp, made FROM filled",
    "SELECT fid, must FROM family",
    "SELECT a.id, b.name, b.code FROM parent a LEFT JOIN parent b ON b.id = a.size",
    "SELECT a.id, a.code, b.id AS bid FROM parent a LEFT JOIN parent b ON b.id = a.id",
    "INSERT INTO parent (id, name) VALUES (50, 'x') RETURNING id, code, name",
    "INSERT INTO parent (id, name, code) VALUES (50, 'x', 'y') RETURNING id, code, name",
    "UPDATE parent SET code = 'x' RETURNING id, code",
    "UPDATE parent SET code = NULL RETURNING id, code",
    "DELETE FROM child RETURNING cid, note",
    "UPDATE parent p SET size = 1 FROM guarded g LEFT JOIN child c ON c.cid = g.gid + 90 WHERE p.id = g.gid RETURNING p.id, c.cid",
    "SELECT left(name, 1) AS x, id FROM parent",
    "SELECT code FROM parent WHERE 1 = 0",
    "SELECT u.code FROM parent u WHERE (u.id, u.code) = (1, 'a')",
    "SELECT code FROM parent WHERE id > 0 -- code IS NOT NULL",
    "SELECT code FROM parent WHERE name <> 'code'",
    'SELECT "code" FROM "parent" WHERE "code" > \'\'',
    "SELECT code AS id, id AS code FROM parent WHERE id > 0",
    "SELECT code FROM ONLY parent",
    "SELECT code FROM parent TABLESAMPLE SYSTEM (100)",
    "SELECT name, cid FROM parent LEFT JOIN child ON parent_id = id WHERE cid > 0",
    "SELECT name, cid FROM parent LEFT JOIN child ON parent_id = id WHERE size > 0",
]
FROM_18 = [
    "UPDATE parent SET size = 5 RETURNING old.id AS a, new.id AS b",
    "INSERT INTO parent (id, name) VALUES (60, 'x') RETURNING old.id AS a, new.id AS b",
    "MERGE INTO parent p USING child c ON c.cid = p.id + 90 WHEN NOT MATCHED BY SOURCE THEN UPDATE SET size = 1 RETURNING p.id, c.cid",
]


@pytest.fixture
def empties(limited_password: str) -> Iterator[tuple[psycopg.Connection[Any], Postgres]]:
    with db.connect(db.TEST_DB, autocommit=True) as admin:
        admin.execute(SCHEMA.encode())
        database = Postgres(db.url(db.TEST_DB) + "?options=-csearch_path%3Dempties")
        try:
            yield admin, database
        finally:
            database.close()
            admin.execute("DROP SCHEMA empties CASCADE")


def check_code(database: Postgres, code: str) -> tuple[str, set[str]]:
    scan = scan_source(code)
    call = scan.calls[0]
    result, _ = check_call(database, call, (), ResultTypes({}).read(call.returns, None))
    return result.status, {f.code + " " + f.message for f in result.findings}


def test_checker_agrees_with_what_really_comes_back(empties: tuple[psycopg.Connection[Any], Postgres]) -> None:
    """Every field says "never empty". A pass must mean no empty value, an error must mean there is one."""
    conn, database = empties
    queries = [*generated_queries(), *HAND_WRITTEN]
    if conn.info.server_version >= 180000:
        queries += FROM_18
    false_alarms, wrong_passes, counts = [], [], Counter[str]()
    seen: dict[str, tuple[dict[str, str], set[str]]] = {}
    for row_set in ROW_SETS:
        conn.execute(row_set.encode())
        for query in queries:
            with conn.transaction(force_rollback=True):
                cursor = conn.execute(query.encode())
                columns = {c.name: "str" if c.type_code in (19, 25) else "int" for c in cursor.description or ()}
                _, empty_columns = seen.setdefault(query, (columns, set()))
                empty_columns.update(name for row in cursor for name, value in zip(columns, row) if value is None)
    for query, (columns, empty_columns) in seen.items():
        for name in columns:  # one column at a time, so one mistake cannot hide another
            fields = ";".join(f"{n}: {'object' if n != name else columns[n]}" for n in columns)
            status, findings = check_code(database, dataclass_code(query, fields))
            empty = name in empty_columns
            wrong_type = any("result-type-mismatch" in f for f in findings)
            assert not wrong_type, (query, name, findings)
            counts[status] += 1
            if status == "fail" and not empty:
                false_alarms.append((query, name))
            if status == "pass" and empty:
                wrong_passes.append((query, name))
    assert not false_alarms and not wrong_passes, "\n".join(map(str, [*false_alarms, "--- wrong passes", *wrong_passes]))
    assert counts["pass"] > 500 and counts["fail"] > 200 and counts["partial"] > 500, counts


ARRIVING = """1::smallint; 1::int; 1::bigint; 1::oid; 1.5::numeric; 1::real; 1::float8; true; 'a'::text; 'a'::varchar; 'a'::char(3);
'a'::name; 'a'::"char"; '\\x00'::bytea; '2026-01-01'::date; '2026-01-01'::timestamp; '2026-01-01'::timestamptz; '08:30'::time;
'08:30'::timetz; '1 day'::interval; gen_random_uuid(); '{}'::jsonb; '[1]'::json; ARRAY[1]; ARRAY[1, NULL]; ARRAY['a']; ARRAY[ARRAY[1]];
int4range(1, 2); '127.0.0.1'::inet; '1'::bit; 1::money; row(1, 2)"""  # fmt: skip
DECLARED: dict[str, Any] = {
    "int": int, "float": (float, int), "str": str, "bool": bool, "bytes": bytes, "Decimal": Decimal, "dt.date": dt.date,
    "dt.datetime": dt.datetime, "dt.time": dt.time, "dt.timedelta": dt.timedelta, "UUID": UUID, "list": list, "Any": object,
}  # fmt: skip


def test_types_agree_with_what_really_comes_back(empties: tuple[psycopg.Connection[Any], Postgres]) -> None:
    conn, database = empties
    counts = Counter[str]()
    for expression in ARRIVING.replace("\n", " ").split("; "):
        query = f"SELECT {expression} AS x"
        value = fetch_all(conn, query)[0]["x"]
        for hint, python_type in DECLARED.items():
            status, findings = check_code(database, dataclass_code(query, f"x: {hint} | None"))
            counts[status] += 1
            assert not (status == "fail" and isinstance(value, python_type)), (query, hint, findings)
            assert not (status == "pass" and not isinstance(value, python_type)), (query, hint, findings)
        for hint in ("list[int] | None", "list[str] | None"):  # a list can hold empty values and other lists
            assert check_code(database, dataclass_code(query, f"x: {hint}"))[0] != "pass"
    assert counts["pass"] > 40 and counts["fail"] > 150, counts


def test_constraint_that_was_never_validated_is_not_trusted(empties: tuple[psycopg.Connection[Any], Postgres]) -> None:
    conn, database = empties
    if conn.info.server_version < 180000:
        pytest.skip("PostgreSQL 18 added NOT NULL constraints that are not validated")
    conn.execute("ALTER TABLE parent ADD CONSTRAINT c NOT NULL code NOT VALID")
    assert check_code(database, dataclass_code("SELECT code FROM parent", "code: str"))[0] == "partial"


def test_row_security_is_not_guessed(empties: tuple[psycopg.Connection[Any], Postgres]) -> None:
    conn, database = empties
    conn.execute("ALTER TABLE parent ENABLE ROW LEVEL SECURITY")
    assert check_code(database, dataclass_code("SELECT code FROM parent", "code: str"))[0] == "partial"


def test_checking_a_result_never_runs_user_functions(empties: tuple[psycopg.Connection[Any], Postgres]) -> None:
    conn, database = empties
    conn.execute(
        "CREATE FUNCTION loud() RETURNS int IMMUTABLE LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'it ran'; END $$"
    )
    status, findings = check_code(database, dataclass_code("SELECT loud() AS x", "x: int"))
    assert (status, len(findings)) == ("partial", 1) and "it ran" not in str(findings)


