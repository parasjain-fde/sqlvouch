from datetime import date

import psycopg


def by_email(conn: psycopg.Connection, email: str = 'emp12@example.com'):
    return conn.execute(
        "SELECT employee_id, first_name, last_name FROM employee WHERE email = %s",
        (email,),
    )


def headcount(conn: psycopg.Connection):
    return conn.execute(
        "SELECT d.name, count(*) FROM employee e JOIN department d USING (department_id) WHERE e.is_active GROUP BY d.name",
    )


def team(conn: psycopg.Connection, manager_id: int = 4):
    return conn.execute(
        "SELECT employee_id, email FROM employee WHERE manager_id = %s AND deleted_at IS NULL",
        (manager_id,),
    )


def salary_now(conn: psycopg.Connection, employee_id: int = 12):
    return conn.execute(
        "SELECT amount FROM current_salary WHERE employee_id = %s",
        (employee_id,),
    )


def salary_history(conn: psycopg.Connection, employee_id: int = 12):
    return conn.execute(
        "SELECT from_date, to_date, amount FROM salary WHERE employee_id = %s ORDER BY from_date",
        (employee_id,),
    )


def pending_leave(conn: psycopg.Connection):
    return conn.execute(
        "SELECT leave_id, employee_id FROM leave_request WHERE status = 'pending' ORDER BY from_date",
    )


def ask_leave(conn: psycopg.Connection, employee_id: int = 12, start: date = date(2027, 1, 4), end: date = date(2027, 1, 8)):
    return conn.execute(
        "INSERT INTO leave_request (employee_id, from_date, to_date) VALUES (%s, %s, %s)",
        (employee_id, start, end,),
    )


def decide_leave(conn: psycopg.Connection, status: str = 'approved', leave_id: int = 3):
    return conn.execute(
        "UPDATE leave_request SET status = %s WHERE leave_id = %s",
        (status, leave_id,),
    )


def leave_report(conn: psycopg.Connection):
    return conn.execute(
        "SELECT upper(status) AS status, count(*) FROM leave_request GROUP BY upper(status)",
    )


def hire(conn: psycopg.Connection, first: str = 'Asha', last: str = 'Rao', email: str = 'asha@example.com', day: date = date(2027, 1, 4)):
    return conn.execute(
        "INSERT INTO employee (first_name, last_name, email, hired_on) VALUES (%s, %s, %s, %s)",
        (first, last, email, day,),
    )
