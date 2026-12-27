"""One correct and one broken query for each practice database."""

from __future__ import annotations

from typing import Any

import pytest

import databases as db
from conftest import Project
from steps import step_2

# database: (correct query, broken query, code the broken one must report)
QUERIES = {
    "sv_night_ward": (
        "SELECT p.full_name, a.arrived_at FROM patient p JOIN admission a USING (patient_id) WHERE a.bed_code IS NULL",
        "SELECT p.full_nme FROM patient p",
        "unknown-column",
    ),
    "sv_deep_space": (
        "SELECT t.probe_code, d.site, t.payload->>'mode' FROM mission.telemetry t LEFT JOIN ground.dish d USING (dish_id)",
        "SELECT probe_code FROM mission.telemetri",
        "unknown-table",
    ),
    "sv_seed_vault": (
        "SELECT v.local_name, (k.home).district, l.lent FROM loan l JOIN variety v USING (variety_id) JOIN keeper k USING (keeper_id)",
        "SELECT sowing_day FROM variety",
        "unknown-column",
    ),
    "sv_guild_market": (
        "SELECT p.handle, i.name, l.price FROM listing l JOIN player p ON p.player_id = l.seller_id JOIN item i USING (item_id)",
        "SELECT handle FROM players",
        "unknown-table",
    ),
    "sv_museum_legacy": (
        'SELECT "Title", "order", "Value_INR" FROM "Artefact" WHERE "GalleryRef" = \'G1\'',
        "SELECT title FROM \"Artefact\"",
        "unknown-column",
    ),
    "sv_monsoon_freight": (
        "SELECT s.departs, h.delay FROM service s JOIN halt h USING (train_no, run_date) WHERE h.reason IS NOT NULL",
        "SELECT delai FROM halt",
        "unknown-column",
    ),
    "sv_company_hr": (
        "SELECT e.first_name, m.first_name AS manager, c.amount FROM employee e LEFT JOIN employee m ON m.employee_id = e.manager_id JOIN current_salary c ON c.employee_id = e.employee_id",
        "SELECT salary FROM current_salary",
        "unknown-column",
    ),
    "sv_online_store": (
        "SELECT o.id, sum(i.quantity * i.unit_price) FROM orders o JOIN order_items i ON i.order_id = o.id GROUP BY o.id",
        "SELECT totl FROM orders",
        "unknown-column",
    ),
    "sv_retail_bank": (
        "SELECT a.balance, l.new_value FROM account a JOIN audit.change_log l ON l.row_key = a.account_no::text",
        "SELECT balance FROM accounts",
        "unknown-table",
    ),
}


def test_every_practice_database_has_queries() -> None:
    assert sorted(QUERIES) == db.PRACTICE_DBS


@pytest.mark.parametrize("name", QUERIES)
def test_the_sample_queries_are_what_they_claim(name: str, login: dict[str, Any]) -> None:
    """Asks PostgreSQL directly, so the tests below cannot be built on a wrong example."""
    correct, broken, code = QUERIES[name]
    sqlstate = {"unknown-column": b"42703", "unknown-table": b"42P01"}[code]
    with db.connect(name, autocommit=True, **login) as conn:
        assert conn.pgconn.prepare(b"", correct.encode()).error_message == b""
        assert conn.pgconn.prepare(b"", broken.encode()).error_field(ord("C")) == sqlstate


@step_2
@pytest.mark.parametrize("name", QUERIES)
def test_correct_query_passes(name: str, login: dict[str, Any], empty_project: Project) -> None:
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url(name, **login))
    report = empty_project.check_query(QUERIES[name][0])
    assert (report.exit_code, report.codes()) == (0, [])


@step_2
@pytest.mark.parametrize("name", QUERIES)
def test_broken_query_fails(name: str, login: dict[str, Any], empty_project: Project) -> None:
    _, broken, code = QUERIES[name]
    empty_project.monkeypatch.setenv("DATABASE_URL", db.url(name, **login))
    report = empty_project.check_query(broken)
    assert (report.exit_code, report.codes()) == (1, [code])
