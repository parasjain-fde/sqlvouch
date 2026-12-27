"""Keep changing four practice databases, like a system in use. Stop with Ctrl+C.

    python testbeds/live.py
    python testbeds/live.py --rate 20 --hold-locks
"""
import argparse
import random
import time
import uuid

from common import connect


def store(c):
    if random.random() < 0.6:
        cust = c.execute("SELECT customer_id, id FROM addresses WHERE id >= (SELECT floor(random()*max(id))+1 FROM addresses) ORDER BY id LIMIT 1").fetchone()
        order = c.execute("INSERT INTO orders (customer_id, address_id, status) VALUES (%s, %s, 'new') RETURNING id", cust).fetchone()[0]
        c.execute("""INSERT INTO order_items SELECT %s, id, 1 + floor(random()*3)::int, price FROM products
                     WHERE id >= (SELECT floor(random()*(max(id)-3))+1 FROM products) ORDER BY id LIMIT %s""", (order, random.randint(1, 3)))
    else:
        row = c.execute("""SELECT id, status FROM orders WHERE status IN ('new','paid','shipped')
                           ORDER BY id DESC LIMIT 1 OFFSET floor(random()*50)::int FOR UPDATE SKIP LOCKED""").fetchone()
        if row:
            nxt = {"new": "paid", "paid": "shipped", "shipped": "delivered"}[row[1]]
            c.execute("UPDATE orders SET status = %s WHERE id = %s", (nxt, row[0]))
            if nxt == "paid":
                c.execute("""INSERT INTO payments (order_id, amount, method, paid_at)
                             SELECT %s, sum(quantity*unit_price), 'upi', now() FROM order_items WHERE order_id = %s""", (row[0], row[0]))


def bank(c):
    acc = c.execute("""SELECT account_no, balance, kind FROM account
                       WHERE account_no >= (SELECT min(account_no) + floor(random()*(max(account_no)-min(account_no))) FROM account)
                         AND closed_on IS NULL ORDER BY account_no LIMIT 1 FOR UPDATE""").fetchone()
    if not acc:
        return
    amount = random.choice([-1, -1, 1]) * random.randint(20, 5000)
    if acc[2] != "loan" and acc[1] + amount < 0:
        amount = -amount
    txn = c.execute("INSERT INTO txn (account_no, amount, note, reference) VALUES (%s, %s, 'UPI transfer', %s) RETURNING txn_id",
                    (acc[0], amount, uuid.uuid4())).fetchone()[0]
    c.execute("UPDATE account SET balance = balance + %s WHERE account_no = %s", (amount, acc[0]))
    c.execute("""INSERT INTO audit.change_log (table_name, row_key, old_value, new_value)
                 VALUES ('account', %s::text, jsonb_build_object('balance', %s::numeric),
                         jsonb_build_object('balance', %s::numeric, 'txn_id', %s::bigint))""",
              (str(acc[0]), acc[1], acc[1] + amount, txn))


def freight(c):
    last = c.execute("""SELECT train_no, run_date, seq, station FROM halt
                        WHERE run_date = (SELECT max(run_date) FROM service) ORDER BY random() LIMIT 1""").fetchone()
    if not last:
        return
    if random.random() < 0.5:
        c.execute("UPDATE halt SET delay = delay + %s * interval '1 minute' WHERE (train_no, run_date, seq) = (%s, %s, %s)",
                  (random.randint(1, 15), *last[:3]))
    else:
        c.execute("""INSERT INTO halt SELECT %s, %s, coalesce(max(seq),0)+1, %s, '0' FROM halt
                     WHERE train_no = %s AND run_date = %s HAVING coalesce(max(seq),0) < 30000""",
                  (last[0], last[1], last[3], last[0], last[1]))


def ward(c):
    roll = random.random()
    if roll < 0.2:
        c.execute("""INSERT INTO admission (patient_id, triage, arrived_at)
                     SELECT patient_id, (enum_range(NULL::triage_level))[1 + floor(random()*4)::int], now()
                     FROM patient WHERE patient_id >= (SELECT floor(random()*max(patient_id))+1 FROM patient) ORDER BY patient_id LIMIT 1""")
        return
    row = c.execute("""SELECT admission_id FROM admission WHERE discharged_at IS NULL AND arrived_at <= now()
                       ORDER BY random() LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
    if not row:
        return
    if roll < 0.85:
        c.execute("INSERT INTO vital_reading VALUES (%s, clock_timestamp(), %s, %s)",
                  (row[0], random.randint(55, 135), round(random.uniform(36, 39.5), 1)))
    else:
        c.execute("UPDATE admission SET discharged_at = now() WHERE admission_id = %s", (row[0],))


JOBS = {"sv_online_store": store, "sv_retail_bank": bank, "sv_monsoon_freight": freight, "sv_night_ward": ward}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rate", type=float, default=5, help="changes per second")
    parser.add_argument("--seconds", type=float, help="stop by itself after this long")
    parser.add_argument("--hold-locks", action="store_true", help="every 20 s keep one change open for 3 s")
    args = parser.parse_args()
    if args.rate <= 0:
        parser.error("--rate must be above 0")
    conns = {db: connect(db, autocommit=True) for db in JOBS}
    done = errors = 0
    started = next_hold = next_report = time.monotonic()
    print("Running. Ctrl+C to stop.")
    try:
        while args.seconds is None or time.monotonic() - started < args.seconds:
            db = random.choice(list(JOBS))
            hold = args.hold_locks and time.monotonic() >= next_hold
            try:
                with conns[db].transaction():
                    JOBS[db](conns[db])
                    if hold:
                        print(f"holding a change open in {db} for 3 s")
                        time.sleep(3)
                        next_hold = time.monotonic() + 20
                done += 1
            except Exception as exc:  # keep running; a schema change under test may break a job
                errors += 1
                print(f"{db}: {type(exc).__name__}: {exc}".splitlines()[0])
                if conns[db].closed or conns[db].broken:
                    conns[db] = connect(db, autocommit=True)
            if time.monotonic() >= next_report:
                print(f"changes: {done:,}  errors: {errors}")
                next_report = time.monotonic() + 10
            time.sleep(1 / args.rate)
    except KeyboardInterrupt:
        pass
    finally:
        for conn in conns.values():
            conn.close()
        print(f"Stopped. changes: {done:,}  errors: {errors}")


if __name__ == "__main__":
    main()
