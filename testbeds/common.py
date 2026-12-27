"""Shared connection helper. Practice databases on this computer only."""
import getpass
import os

import psycopg

_password = None


def connect(db, **kwargs):
    if not (db == "postgres" or db.startswith("sv_")):
        raise SystemExit(f"Refusing to touch database {db!r}: only sv_ databases.")
    global _password
    if _password is None:
        _password = os.environ.get("PGPASSWORD") or getpass.getpass("Password for the postgres user: ")
    return psycopg.connect(
        host="localhost", hostaddr="127.0.0.1", port=int(os.environ.get("PGPORT", "5432")),
        user=os.environ.get("PGUSER", "postgres"), password=_password, dbname=db, **kwargs)
