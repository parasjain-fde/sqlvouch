from datetime import date, datetime

import psycopg
from psycopg.types.json import Jsonb


def far_probes(conn: psycopg.Connection, km: int = 500000000):
    return conn.execute(
        "SELECT probe_code, distance_km FROM mission.probe WHERE distance_km > %s",
        (km,),
    )


def probes_with(conn: psycopg.Connection, instrument: str = 'radar'):
    return conn.execute(
        "SELECT probe_code FROM mission.probe WHERE %s = ANY(instruments)",
        (instrument,),
    )


def dishes(conn: psycopg.Connection):
    return conn.execute(
        "SELECT site, metres FROM ground.dish ORDER BY metres DESC",
    )


def frames_in_mode(conn: psycopg.Connection, mode: str = 'safe'):
    return conn.execute(
        "SELECT count(*) FROM mission.telemetry WHERE payload->>'mode' = %s",
        (mode,),
    )


def latest_signals(conn: psycopg.Connection, probe: str = 'VARUNA'):
    return conn.execute(
        "SELECT received_at, signal_db FROM mission.telemetry WHERE probe_code = %s ORDER BY received_at DESC LIMIT 20",
        (probe,),
    )


def daily_signal(conn: psycopg.Connection, probe: str = 'VARUNA', since: date = date(2026, 1, 1)):
    return conn.execute(
        "SELECT day, avg_db, frames FROM mission.daily_signal WHERE probe_code = %s AND day >= %s ORDER BY day",
        (probe, since,),
    )


def mean_temperature(conn: psycopg.Connection):
    return conn.execute(
        "SELECT probe_code, avg((payload->>'temp_k')::numeric) FROM mission.telemetry GROUP BY probe_code",
    )


def store_frame(conn: psycopg.Connection, probe: str = 'VARUNA', at: datetime = datetime(2026, 12, 1, 8, 0), dish: int = 2, signal: float = -141.5):
    return conn.execute(
        "INSERT INTO mission.telemetry (probe_code, received_at, dish_id, signal_db, payload) VALUES (%s, %s, %s, %s, %s)",
        (probe, at, dish, signal, Jsonb({'temp_k': 90, 'mode': 'safe'}),),
    )


def frames_per_dish(conn: psycopg.Connection):
    return conn.execute(
        "SELECT d.site, count(*) FROM mission.telemetry t JOIN ground.dish d USING (dish_id) GROUP BY d.site",
    )


def register_probe(conn: psycopg.Connection, code: str = 'NOVA-2', launched: date = date(2026, 11, 3), km: int = 1000):
    return conn.execute(
        "INSERT INTO mission.probe (probe_code, launched_on, distance_km) VALUES (%s, %s, %s)",
        (code, launched, km,),
    )
