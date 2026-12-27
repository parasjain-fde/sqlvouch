"""Correct queries on made-up databases, and hard cases written by hand. ``run.py`` breaks the correct ones."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

SCHEMAS = {
    "shop": """
CREATE TYPE order_status AS ENUM ('new', 'paid', 'sent');
CREATE TABLE customers (id serial PRIMARY KEY, name text NOT NULL, email text, joined date NOT NULL, active boolean NOT NULL);
CREATE TABLE products (id serial PRIMARY KEY, title text NOT NULL, price numeric NOT NULL, stock int, tags text[], details jsonb);
CREATE TABLE orders (id serial PRIMARY KEY, customer_id int NOT NULL REFERENCES customers, placed timestamptz NOT NULL,
  shipped timestamptz, status order_status NOT NULL);
CREATE TABLE order_lines (order_id int REFERENCES orders, product_id int REFERENCES products, quantity int NOT NULL CHECK (quantity > 0),
  unit_price numeric NOT NULL, PRIMARY KEY (order_id, product_id));
INSERT INTO customers (name, email, joined, active) SELECT 'c' || n, CASE n % 2 WHEN 0 THEN 'c' || n || '@example.com' END,
  date '2026-01-01' + n, n % 3 > 0 FROM generate_series(1, 12) n;
INSERT INTO products (title, price, stock, tags, details) SELECT 'p' || n, n * 1.5, NULLIF(n % 4, 0), CASE n % 3 WHEN 0 THEN ARRAY['a'] END,
  CASE n % 2 WHEN 0 THEN '{"size": 1}'::jsonb END FROM generate_series(1, 12) n;
INSERT INTO orders (customer_id, placed, shipped, status) SELECT n, timestamptz '2026-03-01' + n * interval '1 day',
  CASE n % 2 WHEN 0 THEN timestamptz '2026-04-01' END, 'paid' FROM generate_series(1, 8) n;
INSERT INTO order_lines SELECT n, n, n, n * 2 FROM generate_series(1, 6) n;""",
    "hr": """
CREATE TABLE departments (id serial PRIMARY KEY, title text NOT NULL, budget numeric);
CREATE TABLE employees (id serial PRIMARY KEY, first_name text NOT NULL, department_id int REFERENCES departments,
  manager_id int REFERENCES employees, hired date NOT NULL, left_on date, salary numeric NOT NULL);
CREATE TABLE absences (id serial PRIMARY KEY, employee_id int NOT NULL REFERENCES employees, starts date NOT NULL, ends date, reason text);
CREATE VIEW current_staff AS SELECT id, first_name, department_id FROM employees WHERE left_on IS NULL;
INSERT INTO departments (title, budget) VALUES ('one', 100), ('two', NULL), ('three', 5);
INSERT INTO employees (first_name, department_id, manager_id, hired, left_on, salary) SELECT 'e' || n, NULLIF(n % 3, 0),
  CASE WHEN n > 2 THEN 1 END, date '2020-01-01' + n, CASE n % 4 WHEN 0 THEN date '2026-01-01' END, n * 100 FROM generate_series(1, 12) n;
INSERT INTO absences (employee_id, starts, ends, reason) SELECT n, date '2026-01-01', CASE n % 2 WHEN 0 THEN date '2026-01-05' END,
  CASE n % 3 WHEN 0 THEN 'ill' END FROM generate_series(1, 7) n;""",
    "warehouse": """
CREATE TABLE places (code text PRIMARY KEY, zone text, max_weight real NOT NULL);
CREATE TABLE items (sku uuid PRIMARY KEY, label text NOT NULL, weight numeric);
CREATE TABLE stock (place_code text NOT NULL REFERENCES places, sku uuid NOT NULL REFERENCES items, amount int NOT NULL,
  counted_at timestamp, PRIMARY KEY (place_code, sku));
CREATE TABLE moves (id bigserial PRIMARY KEY, sku uuid NOT NULL REFERENCES items, from_place text REFERENCES places,
  to_place text NOT NULL REFERENCES places, amount int NOT NULL, took interval);
INSERT INTO places SELECT 'A' || n, CASE n % 2 WHEN 0 THEN 'cold' END, n * 10 FROM generate_series(1, 6) n;
INSERT INTO items SELECT ('00000000-0000-0000-0000-00000000000' || n)::uuid, 'i' || n, CASE n % 2 WHEN 0 THEN n END FROM generate_series(1, 6) n;
INSERT INTO stock SELECT 'A' || n, ('00000000-0000-0000-0000-00000000000' || n)::uuid, n, CASE n % 2 WHEN 0 THEN timestamp '2026-01-01' END
  FROM generate_series(1, 4) n;
INSERT INTO moves (sku, from_place, to_place, amount, took) SELECT sku, CASE amount % 2 WHEN 0 THEN 'A1' END, place_code, amount,
  CASE amount % 2 WHEN 0 THEN interval '1 hour' END FROM stock;""",
}

Values = dict[str, tuple[str, Any]]


@dataclass(frozen=True)
class Query:
    """A correct query. ``values``: type hint and example. ``fields``: the dataclass that fits the result."""

    where: str
    sql: str
    values: Values = field(default_factory=dict)
    fields: Optional[dict[str, str]] = None


DAY = dt.date(2026, 2, 1)
SKU = UUID("00000000-0000-0000-0000-000000000001")
I: Values = {"id": ("int", 2)}
CORRECT = [
    Query("shop", "SELECT id, name, email FROM customers WHERE id = :id", I, {"id": "int", "name": "str", "email": "str | None"}),
    Query("shop", "SELECT id, joined, active FROM customers WHERE name = :name", {"name": ("str", "c2")}, {"id": "int", "joined": "date", "active": "bool"}),
    Query("shop", "SELECT id, title FROM products WHERE price > :low AND price < :high ORDER BY price", {"low": ("Decimal", Decimal(1)), "high": ("int", 9)}, {"id": "int", "title": "str"}),
    Query("shop", "SELECT id, stock, price FROM products", {}, {"id": "int", "stock": "int | None", "price": "Decimal"}),
    Query("shop", "SELECT id FROM products WHERE :tag = ANY(tags)", {"tag": ("str", "a")}),
    Query("shop", "SELECT details->>'size' AS size FROM products WHERE id = ANY(:ids)", {"ids": ("list[int]", [1, 2])}, {"size": "str | None"}),
    Query("shop", "SELECT o.id, c.name, o.shipped FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.placed > :day", {"day": ("date", DAY)}, {"id": "int", "name": "str", "shipped": "datetime | None"}),
    Query("shop", "SELECT c.name, o.placed FROM customers c LEFT JOIN orders o ON o.customer_id = c.id", {}, {"name": "str", "placed": "datetime | None"}),
    Query("shop", "SELECT c.name, count(*) AS orders, sum(l.quantity * l.unit_price) AS total FROM customers c JOIN orders o ON o.customer_id = c.id JOIN order_lines l ON l.order_id = o.id GROUP BY c.name", {}, {"name": "str", "orders": "int", "total": "Decimal | None"}),
    Query("shop", "INSERT INTO customers (name, email, joined, active) VALUES (:name, :email, :day, :active) RETURNING id", {"name": ("str", "x"), "email": ("str", "x"), "day": ("date", DAY), "active": ("bool", True)}, {"id": "int"}),
    Query("shop", "UPDATE products SET stock = stock - :amount WHERE id = :id RETURNING id, stock", {"amount": ("int", 1), **I}, {"id": "int", "stock": "int | None"}),
    Query("shop", "DELETE FROM order_lines WHERE order_id = :id RETURNING product_id", I),
    Query("shop", "WITH big AS (SELECT order_id, sum(quantity) AS amount FROM order_lines GROUP BY order_id) SELECT o.id, b.amount FROM orders o LEFT JOIN big b ON b.order_id = o.id WHERE o.customer_id = :id", I, {"id": "int", "amount": "int | None"}),
    Query("shop", "SELECT id, title, row_number() OVER (ORDER BY price DESC) AS place FROM products LIMIT :n", {"n": ("int", 3)}),
    Query("hr", "SELECT id, first_name, left_on FROM employees WHERE hired >= :day", {"day": ("date", dt.date(2020, 1, 3))}, {"id": "int", "first_name": "str", "left_on": "date | None"}),
    Query("hr", "SELECT e.first_name, m.first_name AS manager FROM employees e LEFT JOIN employees m ON m.id = e.manager_id WHERE e.id = :id", {"id": ("int", 1)}, {"first_name": "str", "manager": "str | None"}),
    Query("hr", "SELECT d.title, avg(e.salary) AS average FROM departments d JOIN employees e ON e.department_id = d.id GROUP BY d.title HAVING count(*) > :least", {"least": ("int", 1)}, {"title": "str", "average": "Decimal | None"}),
    Query("hr", "SELECT id, budget FROM departments WHERE title LIKE :start", {"start": ("str", "t%")}, {"id": "int", "budget": "Decimal | None"}),
    Query("hr", "SELECT id, first_name FROM current_staff WHERE department_id = :id", {"id": ("int", 1)}, {"id": "int | None", "first_name": "str | None"}),
    Query("hr", "SELECT id, coalesce(ends, starts) AS last_day FROM absences WHERE reason IS NOT NULL", {}, {"id": "int", "last_day": "date | None"}),
    Query("hr", "SELECT first_name FROM employees WHERE id NOT IN (SELECT employee_id FROM absences) AND salary BETWEEN :low AND :high", {"low": ("int", 1), "high": ("float", 9999.5)}, {"first_name": "str"}),
    Query("hr", "UPDATE employees SET salary = salary * :factor, department_id = :id WHERE left_on IS NULL", {"factor": ("Decimal", Decimal("1.1")), **I}),
    Query("hr", "INSERT INTO absences (employee_id, starts, reason) VALUES (:id, :day, :reason)", {**I, "day": ("date", DAY), "reason": ("str", "ill")}),
    Query("hr", "SELECT date_trunc('year', hired) AS year, count(*) AS n FROM employees GROUP BY date_trunc('year', hired)", {}, {"year": "datetime | None", "n": "int"}),
    Query("hr", "SELECT id, CASE WHEN left_on IS NULL THEN 'here' ELSE 'gone' END AS state FROM employees WHERE upper(first_name) = :name", {"name": ("str", "E1")}, {"id": "int", "state": "str | None"}),
    Query("warehouse", "SELECT code, zone, max_weight FROM places WHERE code = :code", {"code": ("str", "A2")}, {"code": "str", "zone": "str | None", "max_weight": "float"}),
    Query("warehouse", "SELECT sku, label, weight FROM items WHERE sku = :sku", {"sku": ("UUID", SKU)}, {"sku": "UUID", "label": "str", "weight": "Decimal | None"}),
    Query("warehouse", "SELECT i.label, s.amount, s.counted_at FROM stock s JOIN items i USING (sku) WHERE s.amount >= :least", {"least": ("int", 1)}, {"label": "str", "amount": "int", "counted_at": "datetime | None"}),
    Query("warehouse", "SELECT i.label, s.amount FROM items i LEFT JOIN stock s ON s.sku = i.sku", {}, {"label": "str", "amount": "int | None"}),
    Query("warehouse", "SELECT id, took FROM moves WHERE to_place = :code AND from_place IS NULL", {"code": ("str", "A1")}, {"id": "int", "took": "timedelta | None"}),
    Query("warehouse", "INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount", {"code": ("str", "A1"), "sku": ("UUID", SKU), "amount": ("int", 5)}, {"amount": "int"}),
    Query("warehouse", "UPDATE stock SET counted_at = now() WHERE place_code = :code RETURNING place_code, counted_at", {"code": ("str", "A1")}, {"place_code": "str", "counted_at": "datetime | None"}),
    Query("warehouse", "SELECT zone, sum(amount) AS amount FROM places JOIN stock ON place_code = code GROUP BY zone", {}, {"zone": "str | None", "amount": "int | None"}),
    Query("warehouse", "SELECT label FROM items i WHERE EXISTS (SELECT 1 FROM moves m WHERE m.sku = i.sku AND m.amount > :least)", {"least": ("int", 1)}, {"label": "str"}),
    Query("warehouse", "DELETE FROM moves WHERE amount < :most", {"most": ("int", 3)}),
    # The nine practice databases. Only read, never changed.
    Query("sv_night_ward", "SELECT p.full_name, a.arrived_at FROM patient p JOIN admission a USING (patient_id) WHERE a.bed_code IS NULL LIMIT 5"),
    Query("sv_deep_space", "SELECT t.probe_code, d.site FROM mission.telemetry t LEFT JOIN ground.dish d USING (dish_id) LIMIT 5"),
    Query("sv_seed_vault", "SELECT v.local_name, l.lent FROM loan l JOIN variety v USING (variety_id) LIMIT 5"),
    Query("sv_guild_market", "SELECT p.handle, l.price FROM listing l JOIN player p ON p.player_id = l.seller_id LIMIT 5"),
    Query("sv_museum_legacy", 'SELECT "Title", "order" FROM "Artefact" WHERE "GalleryRef" = :ref LIMIT 5', {"ref": ("str", "G1")}),
    Query("sv_monsoon_freight", "SELECT s.departs, h.delay FROM service s JOIN halt h USING (train_no, run_date) LIMIT 5"),
    Query("sv_company_hr", "SELECT e.first_name, c.amount FROM employee e JOIN current_salary c ON c.employee_id = e.employee_id LIMIT 5"),
    Query("sv_online_store", "SELECT o.id, i.quantity * i.unit_price AS total FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.id > :id LIMIT 5", I),
    Query("sv_retail_bank", "SELECT account_no, balance FROM account LIMIT 5"),
]  # fmt: skip


@dataclass(frozen=True)
class Hard:
    """Written by hand, because breaking a correct query cannot produce it. ``code`` defines ``work(conn)``."""

    kind: str
    code: str
    runs_but_wrong: bool = False
    """It runs without an error, but does not do what the developer meant."""
    limited_user: bool = False


HARD = [
    # --- mistakes that PostgreSQL only finds while running
    Hard("division by zero", "def work(conn):\n    return fetch_all(conn, 'SELECT price / (id - id) AS x FROM products')\n"),
    Hard("text that is not a date", "def work(conn, day: str = 'soon'):\n    return fetch_all(conn, 'SELECT id FROM customers WHERE joined > :day', day=day)\n"),
    Hard("text that is not a value of the enum", "def work(conn, s: str = 'lost'):\n    return fetch_all(conn, 'SELECT id FROM orders WHERE status = :s', s=s)\n"),
    Hard("text that is not a date, plain psycopg", "def work(conn, day: str = 'soon'):\n    conn.execute('SELECT id FROM customers WHERE joined > %s', (day,))\n"),
    Hard("number too large for the column", "def work(conn, n: int = 3_000_000_000):\n    execute(conn, 'UPDATE products SET stock = :n WHERE id = 1', n=n)\n"),
    Hard("NOT NULL column left out of INSERT", "def work(conn):\n    execute(conn, \"INSERT INTO customers (name) VALUES ('x')\")\n"),
    Hard("None for a NOT NULL column", "def work(conn, name: Optional[str] = None):\n    execute(conn, 'UPDATE customers SET name = :name WHERE id = 1', name=name)\n"),
    Hard("CHECK rule broken", "def work(conn):\n    execute(conn, 'UPDATE order_lines SET quantity = 0 WHERE order_id = 1')\n"),
    Hard("missing parent row", "def work(conn):\n    execute(conn, \"INSERT INTO orders (customer_id, placed, status) VALUES (999, now(), 'new')\")\n"),
    Hard("row that already exists", "def work(conn):\n    execute(conn, 'INSERT INTO order_lines VALUES (1, 1, 1, 1)')\n"),
    Hard("no permission", "def work(conn):\n    execute(conn, 'UPDATE customers SET active = false WHERE id = 1')\n", limited_user=True),
    Hard("fetch_one finds several rows", "def work(conn):\n    return fetch_one(conn, 'SELECT id FROM customers')\n"),
    Hard("subquery gives several rows", "def work(conn):\n    return fetch_all(conn, 'SELECT id FROM orders WHERE customer_id = (SELECT id FROM customers)')\n"),
    Hard("empty value inside a list", "@dataclass\nclass Row:\n    x: list[str]\n\ndef work(conn):\n    return fetch_all(conn, 'SELECT ARRAY[name, NULL] AS x FROM customers', returns=Row)\n"),
    # --- mistakes in code that sqlvouch cannot read
    Hard("query built while the program runs", "def work(conn, column='nme'):\n    conn.execute(f'SELECT {column} FROM customers')\n"),
    Hard("query kept on a class", "class Shop:\n    QUERY = 'SELECT nme FROM customers'\n    def run(self, conn):\n        conn.execute(self.QUERY)\n\ndef work(conn):\n    Shop().run(conn)\n"),
    Hard("query passed to another function", "def run(conn, query):\n    conn.execute(query)\n\ndef work(conn):\n    run(conn, 'SELECT nme FROM customers')\n"),
    Hard("query in a database call with another name", "def work(conn):\n    cur = conn.cursor()\n    run = cur.execute\n    run('SELECT nme FROM customers')\n"),
    Hard("ALTER on a missing table", "def work(conn):\n    conn.execute('ALTER TABLE custmers ADD x int')\n"),
    Hard("two statements in one text", "def work(conn):\n    conn.execute('SELECT 1; SELECT nme FROM customers')\n"),
    Hard("COPY from a missing column", "def work(conn):\n    with conn.cursor().copy('COPY customers (nme) TO STDOUT') as c:\n        list(c)\n"),
    Hard("dict value", "def work(conn, d: dict = {}):\n    execute(conn, 'UPDATE products SET details = :d', d=d)\n"),
    Hard("value may be None", "def work(conn, i: Optional[int] = None):\n    return fetch_all(conn, 'SELECT id FROM customers WHERE (:i IS NULL OR id = :i)', i=i)\n"),
    # --- queries that run, but do not do what was meant
    Hard("LEFT JOIN undone by WHERE", "def work(conn):\n    return fetch_all(conn, \"SELECT c.name FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.status = 'paid'\")\n", True),
    Hard("join condition forgotten", "def work(conn):\n    return fetch_all(conn, 'SELECT c.name, o.placed FROM customers c, orders o')\n", True),
    Hard("wrong column with the same type", "def work(conn):\n    return fetch_all(conn, 'SELECT c.name FROM customers c JOIN orders o ON o.id = c.id')\n", True),
    Hard("NOT IN with empty values", "def work(conn):\n    return fetch_all(conn, 'SELECT id FROM customers WHERE id NOT IN (SELECT stock FROM products)')\n", True),
    Hard("DELETE with a wrong WHERE", "def work(conn):\n    execute(conn, 'DELETE FROM order_lines WHERE quantity > 0')\n", True),
    Hard("DELETE with no WHERE", "def work(conn):\n    execute(conn, 'DELETE FROM order_lines')\n", True),
    # --- correct code that is easy to call wrong
    Hard("correct: str hint, but the text is a number", "def work(conn, i: str = '5'):\n    return fetch_all(conn, 'SELECT id FROM customers WHERE id = :i', i=i)\n"),
    Hard("correct: hint of a changed argument", "def work(conn, i: str = '5'):\n    i = int(i)\n    return fetch_all(conn, 'SELECT id FROM customers WHERE id = :i', i=i)\n"),
    Hard("correct: filter that can never be true", "def work(conn):\n    return fetch_all(conn, 'SELECT email FROM customers WHERE id = 1 AND id = 2', returns=str)\n"),
    Hard("correct: this customer has an email", "def work(conn):\n    return fetch_all(conn, 'SELECT email FROM customers WHERE id = 2', returns=str)\n"),
    Hard("correct: app reads numeric as float", "from psycopg.types.numeric import FloatLoader\n\n@dataclass\nclass Row:\n    price: float\n\ndef work(conn):\n    conn.adapters.register_loader('numeric', FloatLoader)\n    return fetch_all(conn, 'SELECT price FROM products', returns=Row)\n"),
    Hard("correct: app sends dict as jsonb", "from psycopg.types.json import JsonbDumper\n\ndef work(conn, d: dict = {}):\n    conn.adapters.register_dumper(dict, JsonbDumper)\n    execute(conn, 'UPDATE products SET details = :d', d=d)\n"),
    Hard("correct: temporary table", "def work(conn):\n    conn.execute('CREATE TEMP TABLE picked (n int)')\n    conn.execute('SELECT n FROM picked')\n"),
    Hard("correct: table name from a list", "def work(conn):\n    for table in ('orders', 'customers'):\n        conn.execute(f'SELECT count(*) FROM {table}')\n"),
    Hard("correct: value checked for None first", "def work(conn, i: Optional[int] = None):\n    if i is None:\n        return []\n    return fetch_all(conn, 'SELECT id FROM customers WHERE (:i IS NULL OR id = :i)', i=i)\n"),
    Hard("correct: percent, colons and quotes", "def work(conn):\n    return fetch_all(conn, \"SELECT 7 % 4 AS a, ':x' AS b, '08:30'::time AS c FROM customers WHERE name LIKE 'c%' -- :y\")\n"),
    Hard("correct: ClientCursor", "import psycopg\n\ndef work(conn, i: str = 'a'):\n    cur = psycopg.ClientCursor(conn)\n    cur.execute('SELECT %s IS NULL', (i,))\n"),
]  # fmt: skip
