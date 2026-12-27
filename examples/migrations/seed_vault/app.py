from decimal import Decimal

import psycopg


def keepers_in(conn: psycopg.Connection, district: str = 'Pune'):
    return conn.execute(
        "SELECT keeper_id, name FROM keeper WHERE (home).district = %s",
        (district,),
    )


def open_loans(conn: psycopg.Connection):
    return conn.execute(
        "SELECT loan_id, keeper_id, lent FROM loan WHERE returned IS NULL ORDER BY lent_on",
    )


def sow_on_day(conn: psycopg.Connection, day: int = 170):
    return conn.execute(
        "SELECT local_name, crop FROM variety WHERE sowing_days @> %s::integer",
        (day,),
    )


def descendants(conn: psycopg.Connection, variety_id: int = 2):
    return conn.execute(
        "SELECT c.local_name, p.local_name AS parent FROM variety c JOIN variety p ON p.variety_id = c.descended_from WHERE p.variety_id = %s",
        (variety_id,),
    )


def lend(conn: psycopg.Connection, variety_id: int = 3, keeper_id: int = 4, grams: Decimal = Decimal('120.5')):
    return conn.execute(
        "INSERT INTO loan (variety_id, keeper_id, lent, season) VALUES (%s, %s, %s, 'rabi')",
        (variety_id, keeper_id, grams,),
    )


def give_back(conn: psycopg.Connection, grams: Decimal = Decimal('300'), loan_id: int = 3):
    return conn.execute(
        "UPDATE loan SET returned = %s WHERE loan_id = %s",
        (grams, loan_id,),
    )


def loans_in_season(conn: psycopg.Connection, season: str = 'zaid'):
    return conn.execute(
        "SELECT count(*) FROM loan WHERE season = %s",
        (season,),
    )


def best_varieties(conn: psycopg.Connection):
    return conn.execute(
        "SELECT v.local_name, avg(l.multiplied) AS gain FROM loan l JOIN variety v USING (variety_id) GROUP BY v.local_name ORDER BY gain DESC NULLS LAST",
    )


def keeper_by_phone(conn: psycopg.Connection, phone: str = 'fake-7'):
    return conn.execute(
        "SELECT keeper_id, name FROM keeper WHERE phone = %s",
        (phone,),
    )


def add_keeper(conn: psycopg.Connection, name: str = 'New Keeper', village: str = 'Village 3', district: str = 'Satara'):
    return conn.execute(
        "INSERT INTO keeper (name, home) VALUES (%s, ROW(%s, %s)::place)",
        (name, village, district,),
    )
