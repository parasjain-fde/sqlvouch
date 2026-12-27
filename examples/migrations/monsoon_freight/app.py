from datetime import date, timedelta
from decimal import Decimal

import psycopg


def halts(conn: psycopg.Connection, train: int = 1005, day: date = date(2026, 6, 10)):
    return conn.execute(
        "SELECT station, delay FROM halt WHERE train_no = %s AND run_date = %s ORDER BY seq",
        (train, day,),
    )


def late_trains(conn: psycopg.Connection, day: date = date(2026, 6, 10)):
    return conn.execute(
        "SELECT DISTINCT train_no FROM halt WHERE run_date = %s AND delay > interval '30 minutes'",
        (day,),
    )


def flood_stations(conn: psycopg.Connection):
    return conn.execute(
        "SELECT code, name FROM station WHERE flood_prone ORDER BY code",
    )


def tonnes_per_cargo(conn: psycopg.Connection):
    return conn.execute(
        "SELECT cargo, sum(tonnes) FROM wagon_load GROUP BY cargo",
    )


def departures(conn: psycopg.Connection, origin: str = 'ST05', day: date = date(2026, 6, 10)):
    return conn.execute(
        "SELECT train_no, departs FROM service WHERE origin = %s AND run_date = %s ORDER BY departs",
        (origin, day,),
    )


def insurance_unknown(conn: psycopg.Connection):
    return conn.execute(
        "SELECT count(*) FROM wagon_load WHERE insured IS NULL",
    )


def add_load(conn: psycopg.Connection, train: int = 1005, day: date = date(2026, 6, 10), cargo: str = 'coal', tonnes: Decimal = Decimal('42.5')):
    return conn.execute(
        "INSERT INTO wagon_load (train_no, run_date, cargo, tonnes) VALUES (%s, %s, %s, %s)",
        (train, day, cargo, tonnes,),
    )


def halts_because_of(conn: psycopg.Connection, reason: str = 'waterlogging'):
    return conn.execute(
        "SELECT count(*) FROM halt WHERE reason = %s",
        (reason,),
    )


def report_delay(conn: psycopg.Connection, delay: timedelta = timedelta(minutes=50), train: int = 1005, day: date = date(2026, 6, 10), seq: int = 2):
    return conn.execute(
        "UPDATE halt SET delay = %s WHERE train_no = %s AND run_date = %s AND seq = %s",
        (delay, train, day, seq,),
    )


def route(conn: psycopg.Connection, train: int = 1005, day: date = date(2026, 6, 10)):
    return conn.execute(
        "SELECT o.name AS origin, d.name AS dest FROM service s JOIN station o ON o.code = s.origin JOIN station d ON d.code = s.dest WHERE s.train_no = %s AND s.run_date = %s",
        (train, day,),
    )
