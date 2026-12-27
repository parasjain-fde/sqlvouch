"""Build the nine practice databases.

    python testbeds/generate.py                 full size, about 1 GB
    python testbeds/generate.py --size small    the small data only
    python testbeds/generate.py --only online_store

Each chosen database is DELETED and built again. All data is invented.
"""
import argparse
import re
import time
from pathlib import Path

from common import connect

HERE = Path(__file__).parent

# Invented names and places, shared by the databases.
HELPERS = """
CREATE SCHEMA gen;
CREATE FUNCTION gen.pick(a text[], n bigint) RETURNS text LANGUAGE sql IMMUTABLE AS
  'SELECT a[1 + (abs(n) % array_length(a,1))::int]';
CREATE FUNCTION gen.first(n bigint) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT gen.pick(ARRAY['Aarav','Vivaan','Aditya','Ishaan','Kabir','Rohan','Arjun','Nikhil','Sanjay','Imran','Harpreet','Joseph',
    'Ananya','Diya','Isha','Meera','Priya','Sneha','Kavya','Pooja','Fatima','Simran','Neha','Lakshmi','Riya','Farhan','Devika'], n) $$;
CREATE FUNCTION gen.last(n bigint) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT gen.pick(ARRAY['Sharma','Patil','Iyer','Nair','Reddy','Gupta','Khan','Singh','Das','Joshi','Kulkarni','Mehta','Bose',
    'Pillai','Fernandes','Chauhan','Yadav','Mishra','Shaikh','Menon','Rao','Verma','Ghosh'], n / 27 + n) $$;
CREATE FUNCTION gen.city(n bigint) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT gen.pick(ARRAY['Pune','Mumbai','Nagpur','Indore','Jaipur','Kochi','Surat','Lucknow','Bhopal','Nashik','Mysuru','Patna'], n) $$;
-- 0 is the most frequent result: a few customers or players do much of the activity.
CREATE FUNCTION gen.skew(n int) RETURNS int LANGUAGE sql VOLATILE AS 'SELECT floor(n * power(random(), 2.5))::int';
"""

# No event may be dated on or after 27 Dec 2026. Planned end dates (leave, projects, loans) may be later.
FULL = {}

FULL["night_ward"] = """
INSERT INTO patient (full_name, birth_date, blood_group)
SELECT gen.first(g) || ' ' || gen.last(g), CASE WHEN g % 19 = 0 THEN NULL ELSE date '1935-01-01' + (random()*32000)::int END,
       CASE WHEN g % 13 = 0 THEN NULL ELSE gen.pick(ARRAY['O+','B+','A+','AB+','O+','B+','A+','O-','B-','A-','AB-'], (random()*1000)::int) END
FROM generate_series(1,40000) g;
INSERT INTO bed SELECT 'B' || g, gen.pick(ARRAY['resus','acute','observation'], g), g % 17 <> 0 FROM generate_series(1,120) g;
INSERT INTO admission (patient_id, bed_code, triage, arrived_at, discharged_at)
SELECT 1 + gen.skew(40000),
       CASE WHEN g > 69970 THEN NULL ELSE 'B' || (1 + g % 120) END,
       (enum_range(NULL::triage_level))[CASE WHEN r < 0.08 THEN 1 WHEN r < 0.3 THEN 2 WHEN r < 0.65 THEN 3 ELSE 4 END],
       t, CASE WHEN g > 69900 THEN NULL ELSE t + (1 + random()*30) * interval '1 hour' END
FROM (SELECT g, random() AS r,
             timestamptz '2025-01-01 00:00+05:30' + floor(g * 724.0 / 70000) * interval '1 day'
             + (CASE WHEN random() < 0.6 THEN (19 + floor(random()*9))::int % 24 ELSE 4 + floor(random()*15)::int END) * interval '1 hour'
             + random() * interval '59 minutes' AS t
      FROM generate_series(1,70000) g) x;
INSERT INTO vital_reading
SELECT a.admission_id, a.arrived_at + n * interval '30 minutes', 55 + (random()*80)::int,
       CASE WHEN random() < 0.03 THEN NULL ELSE 36 + round((random()*3.5)::numeric, 1) END
FROM admission a, generate_series(1,8) n ORDER BY a.admission_id, n LIMIT 500000;
"""

FULL["deep_space"] = """
INSERT INTO mission.probe
SELECT (ARRAY['AKASH','VARUNA','TARA','SURYA'])[1 + g % 4] || '-' || g, date '2012-01-01' + g*311,
       (ARRAY['{camera,magnetometer}','{radar}','{}','{spectrometer,camera}'])[1 + g % 4]::text[], 90000000 + g::numeric * 410000000
FROM generate_series(1,12) g;
INSERT INTO ground.dish SELECT g, (ARRAY['Ladakh','Atacama','Canberra','Goldstone','Madrid','Bengaluru','Hanle','Malargue'])[g], 18 + g*6 FROM generate_series(1,8) g;
INSERT INTO mission.telemetry
SELECT p.probe_code, timestamp '2025-01-01' + g * interval '208.6 seconds',
       CASE WHEN random() < 0.05 THEN NULL ELSE 1 + (random()*7)::int END,
       -140 - random()*20 - CASE WHEN g % 5000 < 40 THEN 35 ELSE 0 END,
       jsonb_build_object('temp_k', 80 + (random()*50)::int, 'mode', CASE WHEN g % 5000 < 40 THEN 'safe' WHEN random() < 0.7 THEN 'cruise' ELSE 'science' END,
                          'battery_pct', 60 + (random()*40)::int),
       decode(md5(g::text), 'hex')
FROM generate_series(1,300000) g
JOIN (SELECT probe_code, row_number() OVER (ORDER BY probe_code) - 1 AS i FROM mission.probe) p ON p.i = g % 12;
REFRESH MATERIALIZED VIEW mission.daily_signal;
"""

FULL["seed_vault"] = """
INSERT INTO variety (local_name, crop, descended_from, sowing_days)
SELECT gen.pick(ARRAY['Kala','Safed','Lal','Desi','Gavthi','Motli','Sona','Kasturi'], g) || ' ' || g,
       (ARRAY['rice','millet','pulse','gourd','sorghum','wheat'])[1 + g % 6],
       CASE WHEN g > 20 THEN 1 + (random()*(g-2))::int END, int4range(100 + g % 200, 130 + g % 200 + g % 40)
FROM generate_series(1,600) g;
INSERT INTO keeper (name, home, phone)
SELECT gen.first(g) || ' ' || gen.last(g), ROW('Village ' || g % 90, (ARRAY['Pune','Satara','Nashik','Kolhapur','Sangli'])[1 + g % 5])::place,
       CASE WHEN g % 6 = 0 THEN NULL ELSE 'fake-' || g END
FROM generate_series(1,8000) g;
INSERT INTO loan (variety_id, keeper_id, lent, returned, lent_on, season)
SELECT 1 + gen.skew(600), 1 + (random()*7999)::int, q,
       CASE WHEN g > 110000 OR random() < 0.12 THEN NULL ELSE round((q * (0.6 + random()*1.6))::numeric, 2) END,
       d, CASE WHEN extract(month FROM d) BETWEEN 6 AND 9 THEN 'kharif' WHEN extract(month FROM d) BETWEEN 3 AND 5 THEN 'zaid' ELSE 'rabi' END
FROM (SELECT g, 50 + (random()*2000)::int AS q, date '2019-01-01' + (g * 2900.0 / 120000)::int AS d FROM generate_series(1,120000) g) x;
"""

FULL["guild_market"] = """
INSERT INTO player (player_id, handle, gold, banned, updated_at)
SELECT md5('p'||g)::uuid, gen.pick(ARRAY['hero','mage','rogue','sage','druid'], g) || '_' || g, (power(random(), 6) * 5000000)::bigint,
       random() < 0.02, timestamptz '2026-12-26' - random() * interval '400 days'
FROM generate_series(1,30000) g;
INSERT INTO guild (name, leader_id) SELECT 'Guild ' || g, md5('p'||g)::uuid FROM generate_series(1,150) g;
ALTER TABLE player DISABLE TRIGGER player_touch;
UPDATE player SET guild_id = 1 + abs(hashtext(handle)) % 150 WHERE abs(hashtext(handle || 'g')) % 4 <> 0;
ALTER TABLE player ENABLE TRIGGER player_touch;
INSERT INTO item (name, rarity, stats)
SELECT gen.pick(ARRAY['Sword','Bow','Ring','Cloak','Potion','Shield'], g) || ' ' || g, 1 + floor(5 * power(random(), 3))::int, json_build_object('power', g % 90)
FROM generate_series(1,2000) g;
INSERT INTO listing (seller_id, item_id, price, sold_to)
SELECT md5('p'||s)::uuid, 1 + gen.skew(2000), 10 + (power(random(), 4) * 100000)::bigint,
       CASE WHEN random() < 0.65 THEN md5('p'|| (1 + (s + 7 + (random()*20000)::int % 29000) % 30000))::uuid END
FROM (SELECT g, 1 + gen.skew(30000) AS s FROM generate_series(1,250000) g) x;
"""

FULL["museum_legacy"] = """
INSERT INTO "Gallery" SELECT 'G' || g, g % 4, CASE WHEN g % 11 = 0 THEN 'Y' WHEN g % 13 = 0 THEN NULL ELSE 'N' END FROM generate_series(1,40) g;
INSERT INTO "Artefact"
SELECT g, CASE WHEN g % 17 = 0 THEN NULL ELSE gen.pick(ARRAY['Coin','Seal','Bowl','Figurine','Manuscript','Bead string'], g) || ', ' || gen.city(g/7) END,
       CASE g % 6 WHEN 0 THEN 'unknown' WHEN 1 THEN NULL WHEN 2 THEN 'c. ' || (1900 + g % 90) WHEN 3 THEN (1900 + g % 100)::text || '?' ELSE (1860 + g % 150)::text END,
       (random()*500)::int, CASE WHEN g % 231 = 0 THEN 'G99' ELSE 'G' || (1 + g % 40) END, round((power(random(), 4) * 900000)::numeric, 2)::money
FROM generate_series(1,40000) g;
INSERT INTO movement_log
SELECT 1 + (random()*39999)::int, 'G' || (1 + g % 40), 'G' || (1 + (g+3) % 40), timestamp '1995-01-01' + g * interval '83 minutes',
       CASE WHEN g % 9 = 0 THEN gen.pick(ARRAY['for cleaning','CHECK','??','moved back','see register'], g/9) END
FROM generate_series(1,200000) g;
INSERT INTO loan_out
SELECT 1 + g % 1500, gen.city(g) || ' Art House', daterange(date '2018-01-01' + (g/1500)*900, date '2018-01-01' + (g/1500)*900 + 30 + g % 300)
FROM generate_series(1,3000) g;
"""

FULL["monsoon_freight"] = """
INSERT INTO station SELECT 'S' || lpad(g::text,3,'0'), gen.city(g) || ' Yard ' || g, g % 4 = 0 FROM generate_series(1,150) g;
INSERT INTO service
SELECT 1000 + t, date '2026-03-02' + d, 'S' || lpad((1 + t % 150)::text,3,'0'), 'S' || lpad((1 + (t+59) % 150)::text,3,'0'), time '00:00' + t * interval '7 minutes'
FROM generate_series(0,299) d, generate_series(1,200) t;
INSERT INTO halt
SELECT train_no, run_date, s, 'S' || lpad((1 + (train_no + s*7) % 150)::text,3,'0'),
       (CASE WHEN wet THEN 20 + random()*160 ELSE power(random(),3)*40 END)::int * interval '1 minute',
       CASE WHEN wet THEN gen.pick(ARRAY['waterlogging','landslip','signal failure'], (random()*100)::int) END
FROM (SELECT train_no, run_date, s, random() < CASE WHEN extract(month FROM run_date) BETWEEN 6 AND 9 THEN 0.28 ELSE 0.03 END AS wet
      FROM service, generate_series(1,6) s) x;
INSERT INTO wagon_load (train_no, run_date, cargo, tonnes, insured)
SELECT train_no, run_date, gen.pick(ARRAY['coal','grain','cement','steel','salt','fertiliser'], (random()*1000)::int), 20 + round((random()*40)::numeric,2),
       CASE WHEN random() < 0.1 THEN NULL ELSE random() < 0.7 END
FROM service, generate_series(1,15) n;
"""

FULL["company_hr"] = """
INSERT INTO department (name)
SELECT unnest(ARRAY['Engineering','Sales','Finance','HR','Support','Legal','Marketing','Operations','Procurement','Quality','Security','Data',
  'Design','Product','Training','Admin','Audit','Research','Logistics','Facilities','Payroll','Compliance','Analytics','Infrastructure','Customer Success']);
INSERT INTO employee (first_name,last_name,email,department_id,manager_id,hired_on,is_active,deleted_at)
SELECT gen.first(g), gen.last(g), 'emp' || g || '@example.com', CASE WHEN g % 211 = 0 THEN NULL ELSE 1 + gen.skew(25) END,
       CASE WHEN g > 20 THEN 1 + (g % CASE WHEN g > 1500 THEN 1500 ELSE 20 END) END, date '2010-01-01' + (g * 4700.0 / 30000)::int,
       g % 9 <> 0 OR g <= 1500,
       CASE WHEN g % 9 = 0 AND g > 1500 THEN timestamptz '2024-06-01' + random() * interval '900 days' END
FROM generate_series(1,30000) g;
INSERT INTO salary
SELECT employee_id, hired_on + (n * step)::int, CASE WHEN n < 3 THEN hired_on + ((n+1) * step)::int - 1 END,
       round(((350000 + (employee_id * 7919) % 1500000) * power(1.09, n))::numeric, -2)
FROM (SELECT employee_id, hired_on, (date '2026-04-01' - hired_on) / 4.0 AS step FROM employee) e, generate_series(0,3) n;
INSERT INTO project (code, ends_on) SELECT 'PRJ-' || g, CASE WHEN g % 3 = 0 THEN date '2025-01-01' + g END FROM generate_series(1,500) g;
INSERT INTO assignment SELECT e, 1 + (e*7 + n*167) % 500, (ARRAY[50,30,20])[n+1] FROM generate_series(1,30000) e, generate_series(0,2) n;
INSERT INTO leave_request (employee_id,from_date,to_date,status)
SELECT 1 + (random()*29999)::int, d, d + (power(random(),3)*10)::int,
       CASE WHEN g > 396000 THEN 'pending' WHEN random() < 0.9 THEN 'approved' ELSE 'rejected' END
FROM (SELECT g, date '2023-01-01' + (g * 1450.0 / 400000)::int AS d FROM generate_series(1,400000) g) x;
"""

FULL["online_store"] = """
INSERT INTO customers (name,email,phone,created_at)
SELECT gen.first(g) || ' ' || gen.last(g), 'buyer' || g || '@example.com', CASE WHEN g % 7 <> 0 THEN 'fake-' || g END,
       timestamptz '2023-01-01' + g * interval '7 minutes'
FROM generate_series(1,150000) g;
-- addresses 1..150000 are each customer's default one
INSERT INTO addresses (customer_id,city,pincode,is_default)
SELECT 1 + (g-1) % 150000, gen.city(g), lpad((400000 + g % 9999)::text,6,'0'), g <= 150000 FROM generate_series(1,200000) g;
INSERT INTO categories (parent_id,name)
SELECT CASE WHEN g > 8 THEN 1 + g % 8 END,
       CASE WHEN g <= 8 THEN (ARRAY['Home','Electronics','Fashion','Grocery','Books','Toys','Beauty','Sports'])[g] ELSE 'Range ' || g END
FROM generate_series(1,40) g;
INSERT INTO products (sku,name,category_id,price,stock)
SELECT 'SKU-' || g, gen.pick(ARRAY['Steel','Cotton','Smart','Classic','Compact','Bamboo'], g) || ' ' ||
       gen.pick(ARRAY['Bottle','Kurta','Speaker','Lamp','Notebook','Mixer','Backpack'], g/6) || ' ' || g,
       CASE WHEN g % 97 = 0 THEN NULL ELSE 9 + g % 32 END, 49 + (power(random(),3) * 20000)::int, (random()*400)::int
FROM generate_series(1,5000) g;
-- about a third of orders fall in the October-November festival weeks
INSERT INTO orders (customer_id,address_id,status,ordered_at)
SELECT c, c, CASE WHEN g % 20 < 1 THEN 'new' WHEN g % 20 < 4 THEN 'cancelled' WHEN g % 20 < 6 THEN 'paid' WHEN g % 20 < 8 THEN 'shipped' ELSE 'delivered' END, t
FROM (SELECT g, 1 + gen.skew(150000) AS c,
             CASE WHEN random() < 0.25 THEN (CASE WHEN random() < 0.5 THEN timestamptz '2025-10-01' ELSE timestamptz '2026-10-01' END) + random() * interval '45 days'
                  ELSE timestamptz '2025-01-01' + random() * interval '724 days 23 hours 50 minutes' END AS t
      FROM generate_series(1,500000) g) x
ORDER BY t;
INSERT INTO order_items
SELECT x.o, p.id, x.q, p.price
FROM (SELECT o, 1 + (b + n * 997) % 5000 AS pid, 1 + gen.skew(4) AS q
      FROM (SELECT o, gen.skew(5000) AS b FROM generate_series(1,500000) o OFFSET 0) picked
      CROSS JOIN LATERAL generate_series(1, 1 + o % 4) n) x
JOIN products p ON p.id = x.pid
ORDER BY x.o, p.id;
INSERT INTO payments (order_id,amount,method,paid_at)
SELECT o.id, sum(i.quantity * i.unit_price), gen.pick(ARRAY['upi','upi','upi','card','card','cod'], o.id), o.ordered_at + interval '3 minutes'
FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.status IN ('paid','shipped','delivered') GROUP BY o.id ORDER BY o.id;
"""

FULL["retail_bank"] = """
INSERT INTO branch SELECT 'FAKE000' || lpad(g::text,4,'0'), gen.city(g) FROM generate_series(1,200) g;
INSERT INTO client (full_name,kyc_done) SELECT gen.first(g) || ' ' || gen.last(g), g % 29 <> 0 FROM generate_series(1,100000) g;
-- accounts 1..100000 are savings, then current and loan accounts
INSERT INTO account
SELECT 90000000 + g, 1 + (g-1) % 100000, 'FAKE000' || lpad((1 + g % 200)::text,4,'0'),
       CASE WHEN g <= 100000 THEN 'savings' WHEN g % 3 = 0 THEN 'loan' ELSE 'current' END, 0,
       CASE WHEN g % 67 = 0 THEN date '2026-03-31' END
FROM generate_series(1,130000) g;
-- loans start with the amount lent
INSERT INTO txn (account_no,amount,made_at,note)
SELECT account_no, -(100000 + (account_no % 90) * 10000), timestamptz '2024-12-15', 'Loan disbursed' FROM account WHERE kind = 'loan';
-- salary on the first of the month
INSERT INTO txn (account_no,amount,made_at,note)
SELECT 90000000 + a, 25000 + (a * 137) % 90000, timestamptz '2025-01-01 10:00+05:30' + m * interval '1 month', 'Salary'
FROM generate_series(1,12000) a, generate_series(0,23) m;
-- daily spending and transfers
INSERT INTO txn (account_no,amount,made_at,note)
SELECT 90000000 + 1 + gen.skew(130000),
       CASE WHEN random() < 0.7 THEN -(20 + (power(random(),4)*8000)::int) ELSE 100 + (power(random(),3)*20000)::int END,
       timestamptz '2025-01-01' + g * interval '90.7 seconds',
       gen.pick(ARRAY['UPI transfer','UPI payment','Card payment','ATM withdrawal','NEFT'], (random()*1000)::int)
FROM generate_series(1,690000) g;
-- no savings or current account may end below zero
INSERT INTO txn (account_no,amount,made_at,note)
SELECT a.account_no, 1000 - coalesce(sum(t.amount),0) , timestamptz '2024-12-31', 'Opening balance'
FROM account a LEFT JOIN txn t USING (account_no) WHERE a.kind <> 'loan'
GROUP BY a.account_no HAVING coalesce(sum(t.amount),0) <= 0;
UPDATE account a SET balance = s.total FROM (SELECT account_no, sum(amount) AS total FROM txn GROUP BY account_no) s WHERE s.account_no = a.account_no;
INSERT INTO audit.change_log (table_name,row_key,old_value,new_value,changed_by,changed_at)
SELECT 'account', account_no::text, NULL, jsonb_build_object('txn_id', txn_id, 'amount', amount), 'core_batch', made_at
FROM txn ORDER BY made_at DESC, txn_id LIMIT 100000;
"""

# Every one of these must return 0.
CHECKS = {
    "online_store": [
        "SELECT count(*) FROM payments p JOIN (SELECT order_id, sum(quantity*unit_price) t FROM order_items GROUP BY 1) i USING (order_id) WHERE p.amount <> i.t",
        "SELECT count(*) FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.ordered_at < c.created_at"],
    "retail_bank": [
        "SELECT count(*) FROM account a LEFT JOIN (SELECT account_no, sum(amount) t FROM txn GROUP BY 1) s USING (account_no) WHERE a.balance <> coalesce(s.t,0)"],
    "company_hr": [
        "SELECT count(*) FROM salary s JOIN employee e USING (employee_id) WHERE s.from_date < e.hired_on OR s.to_date < s.from_date"],
    "night_ward": [
        "SELECT count(*) FROM vital_reading v JOIN admission a USING (admission_id) WHERE v.taken_at < a.arrived_at"],
}

TABLES = """
SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r','p') AND NOT c.relispartition AND n.nspname NOT IN ('pg_catalog','information_schema','gen')
ORDER BY 1
"""


def build(path, size):
    name = re.sub(r"^\d+_", "", path.stem)
    db = "sv_" + name
    start = time.time()
    with connect("postgres", autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {db} ENCODING 'UTF8' TEMPLATE template0")
    with connect(db, autocommit=True) as conn:
        conn.execute(path.read_text(encoding="utf-8"))
        tables = [r[0] for r in conn.execute(TABLES)]
        if size == "full":
            conn.execute(HELPERS)
            # one worker and a fixed seed: the same data on every run
            conn.execute("SET max_parallel_workers_per_gather = 0")
            conn.execute("SET synchronous_commit = off")
            with conn.transaction():
                conn.execute("SELECT setseed(0.42)")
                conn.execute(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE")
                conn.execute(FULL[name])
            conn.execute("DROP SCHEMA gen CASCADE")
        conn.execute("VACUUM ANALYZE")
        print(f"\n{db}")
        problems = 0
        for table in tables:
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            # the small bank data has no audit entries
            empty = count == 0 and size == "full"
            problems += empty
            print(f"  {table:<28} {count:>10,}{'   EMPTY!' if empty else ''}")
        for check in CHECKS.get(name, []) if size == "full" else []:
            bad = conn.execute(check).fetchone()[0]
            if bad:
                problems += 1
                print(f"  CHECK FAILED ({bad:,} rows): {check}")
        bytes_ = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    print(f"  size {bytes_ / 1024**2:,.0f} MB, built in {time.time() - start:,.0f} s")
    return bytes_, problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--size", choices=["small", "full"], default="full")
    parser.add_argument("--only", help="one database, e.g. online_store")
    args = parser.parse_args()
    files = sorted(HERE.glob("0*.sql"))
    if args.only:
        files = [f for f in files if f.stem.endswith(args.only.removeprefix("sv_"))]
        if not files:
            raise SystemExit("No such database.")
    results = [build(f, args.size) for f in files]
    print(f"\nTotal {sum(b for b, _ in results) / 1024**2:,.0f} MB, problems: {sum(p for _, p in results)}")
    raise SystemExit(1 if any(p for _, p in results) else 0)


if __name__ == "__main__":
    main()
