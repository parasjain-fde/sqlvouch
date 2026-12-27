from datetime import date

import psycopg


def find_patient(conn: psycopg.Connection, patient_id: int = 7):
    return conn.execute(
        "SELECT patient_id, full_name, birth_date FROM patient WHERE patient_id = %s",
        (patient_id,),
    )


def free_beds(conn: psycopg.Connection, ward: str = 'acute'):
    return conn.execute(
        "SELECT bed_code FROM bed WHERE ward = %s AND in_service ORDER BY bed_code",
        (ward,),
    )


def waiting_list(conn: psycopg.Connection):
    return conn.execute(
        "SELECT admission_id, full_name, triage FROM waiting_for_bed ORDER BY arrived_at",
    )


def red_patients_now(conn: psycopg.Connection):
    return conn.execute(
        "SELECT count(*) FROM admission WHERE triage = 'red' AND discharged_at IS NULL",
    )


def admissions_by_triage(conn: psycopg.Connection, triage: str = 'red'):
    return conn.execute(
        "SELECT admission_id, arrived_at FROM admission WHERE triage = %s ORDER BY arrived_at",
        (triage,),
    )


def admit(conn: psycopg.Connection, patient_id: int = 7, bed_code: str = 'B3', triage: str = 'yellow'):
    return conn.execute(
        "INSERT INTO admission (patient_id, bed_code, triage, arrived_at) VALUES (%s, %s, %s, now())",
        (patient_id, bed_code, triage,),
    )


def discharge(conn: psycopg.Connection, admission_id: int = 5):
    return conn.execute(
        "UPDATE admission SET discharged_at = now() WHERE admission_id = %s",
        (admission_id,),
    )


def latest_vitals(conn: psycopg.Connection, admission_id: int = 5):
    return conn.execute(
        "SELECT taken_at, pulse, temp_c FROM vital_reading WHERE admission_id = %s ORDER BY taken_at DESC LIMIT 5",
        (admission_id,),
    )


def beds_used_per_ward(conn: psycopg.Connection):
    return conn.execute(
        "SELECT b.ward, count(*) FROM admission a JOIN bed b USING (bed_code) WHERE a.discharged_at IS NULL GROUP BY b.ward",
    )


def add_patient(conn: psycopg.Connection, name: str = 'New Patient', born: date = date(1990, 5, 1)):
    return conn.execute(
        "INSERT INTO patient (full_name, birth_date) VALUES (%s, %s)",
        (name, born,),
    )
