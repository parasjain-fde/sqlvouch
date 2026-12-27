from datetime import date

import psycopg


def artefact(conn: psycopg.Connection, number: int = 12):
    return conn.execute(
        """SELECT "Title", "Year Found" FROM "Artefact" WHERE "ArtefactNo" = %s""",
        (number,),
    )


def on_shelf(conn: psycopg.Connection, gallery: str = 'G2'):
    return conn.execute(
        """SELECT "Title" FROM "Artefact" WHERE "GalleryRef" = %s ORDER BY "order" """,
        (gallery,),
    )


def open_galleries(conn: psycopg.Connection):
    return conn.execute(
        """SELECT "Ref", "Floor" FROM "Gallery" WHERE "Closed" = 'N'""",
    )


def movements(conn: psycopg.Connection, number: int = 12):
    return conn.execute(
        """SELECT moved_from, moved_to, moved_on FROM movement_log WHERE "ArtefactNo" = %s ORDER BY moved_on""",
        (number,),
    )


def log_movement(conn: psycopg.Connection, number: int = 12, start: str = 'G1', end: str = 'G2'):
    return conn.execute(
        """INSERT INTO movement_log ("ArtefactNo", moved_from, moved_to, moved_on) VALUES (%s, %s, %s, now())""",
        (number, start, end,),
    )


def on_loan(conn: psycopg.Connection, day: date = date(2026, 2, 10)):
    return conn.execute(
        "SELECT borrower FROM loan_out WHERE period @> %s::date",
        (day,),
    )


def value_per_gallery(conn: psycopg.Connection):
    return conn.execute(
        """SELECT "GalleryRef", sum("Value_INR") FROM "Artefact" GROUP BY "GalleryRef" """,
    )


def movements_per_year(conn: psycopg.Connection):
    return conn.execute(
        "SELECT date_trunc('year', moved_on) AS year, count(*) FROM movement_log GROUP BY year",
    )


def lend_out(conn: psycopg.Connection, number: int = 3, borrower: str = 'Town Hall', start: date = date(2027, 1, 1), end: date = date(2027, 2, 1)):
    return conn.execute(
        """INSERT INTO loan_out ("ArtefactNo", borrower, period) VALUES (%s, %s, daterange(%s, %s))""",
        (number, borrower, start, end,),
    )


def close_gallery(conn: psycopg.Connection, ref: str = 'G3'):
    return conn.execute(
        """UPDATE "Gallery" SET "Closed" = 'Y' WHERE "Ref" = %s""",
        (ref,),
    )
