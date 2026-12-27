from decimal import Decimal

import psycopg


def product(conn: psycopg.Connection, sku: str = 'SKU-10'):
    return conn.execute(
        "SELECT id, name, price FROM products WHERE sku = %s",
        (sku,),
    )


def orders_of(conn: psycopg.Connection, customer_id: int = 20):
    return conn.execute(
        "SELECT id, status, ordered_at FROM orders WHERE customer_id = %s ORDER BY ordered_at DESC",
        (customer_id,),
    )


def ship(conn: psycopg.Connection, order_id: int = 6):
    return conn.execute(
        "UPDATE orders SET status = 'shipped' WHERE id = %s AND status = 'paid'",
        (order_id,),
    )


def order_total(conn: psycopg.Connection, order_id: int = 6):
    return conn.execute(
        "SELECT sum(quantity * unit_price) FROM order_items WHERE order_id = %s",
        (order_id,),
    )


def revenue_per_method(conn: psycopg.Connection):
    return conn.execute(
        "SELECT method, sum(amount) FROM payments GROUP BY method",
    )


def default_address(conn: psycopg.Connection, customer_id: int = 20):
    return conn.execute(
        "SELECT city, pincode FROM addresses WHERE customer_id = %s AND is_default",
        (customer_id,),
    )


def find_customer(conn: psycopg.Connection, email: str = 'Buyer20@example.com'):
    return conn.execute(
        "SELECT id, name, phone FROM customers WHERE lower(email) = lower(%s)",
        (email,),
    )


def low_stock(conn: psycopg.Connection, below: int = 5):
    return conn.execute(
        "SELECT sku, name, stock FROM products WHERE stock < %s ORDER BY stock",
        (below,),
    )


def pay(conn: psycopg.Connection, order_id: int = 6, amount: Decimal = Decimal('499.00'), method: str = 'upi'):
    return conn.execute(
        "INSERT INTO payments (order_id, amount, method, paid_at) VALUES (%s, %s, %s, now())",
        (order_id, amount, method,),
    )


def place_order(conn: psycopg.Connection, customer_id: int = 20, address_id: int = 20):
    return conn.execute(
        "INSERT INTO orders (customer_id, address_id) VALUES (%s, %s) RETURNING id",
        (customer_id, address_id,),
    )
