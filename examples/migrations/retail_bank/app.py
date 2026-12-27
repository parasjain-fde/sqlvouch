from datetime import date
from decimal import Decimal
from uuid import UUID

import psycopg


def balance(conn: psycopg.Connection, account_no: int = 90000007):
    return conn.execute(
        "SELECT balance FROM account WHERE account_no = %s",
        (account_no,),
    )


def recent_transactions(conn: psycopg.Connection, account_no: int = 90000007):
    return conn.execute(
        "SELECT txn_id, amount, made_at FROM txn WHERE account_no = %s ORDER BY made_at DESC LIMIT 10",
        (account_no,),
    )


def post(conn: psycopg.Connection, account_no: int = 90000007, amount: Decimal = Decimal('250.00'), note: str = 'Cash'):
    return conn.execute(
        "INSERT INTO txn (account_no, amount, note) VALUES (%s, %s, %s)",
        (account_no, amount, note,),
    )


def clients_to_verify(conn: psycopg.Connection):
    return conn.execute(
        "SELECT client_id, full_name FROM client WHERE NOT kyc_done",
    )


def open_savings_per_city(conn: psycopg.Connection):
    return conn.execute(
        "SELECT b.city, count(*) FROM account a JOIN branch b USING (ifsc) WHERE a.kind = 'savings' AND a.closed_on IS NULL GROUP BY b.city",
    )


def change_balance(conn: psycopg.Connection, amount: Decimal = Decimal('250.00'), account_no: int = 90000007):
    return conn.execute(
        "UPDATE account SET balance = balance + %s WHERE account_no = %s",
        (amount, account_no,),
    )


def audit_trail(conn: psycopg.Connection, table: str = 'account', key: str = '90000007'):
    return conn.execute(
        "SELECT changed_at, old_value, new_value FROM audit.change_log WHERE table_name = %s AND row_key = %s ORDER BY changed_at",
        (table, key,),
    )


def monthly_totals(conn: psycopg.Connection, since: date = date(2026, 1, 1)):
    return conn.execute(
        "SELECT date_trunc('month', made_at) AS month, sum(amount) FROM txn WHERE made_at >= %s GROUP BY month",
        (since,),
    )


def branch_accounts(conn: psycopg.Connection, ifsc: str = 'FAKE0000003'):
    return conn.execute(
        "SELECT c.full_name, a.account_no FROM client c JOIN account a USING (client_id) WHERE a.ifsc = %s",
        (ifsc,),
    )


def by_reference(conn: psycopg.Connection, reference: UUID = UUID('00000000-0000-0000-0000-000000000001')):
    return conn.execute(
        "SELECT txn_id, amount FROM txn WHERE reference = %s",
        (reference,),
    )
