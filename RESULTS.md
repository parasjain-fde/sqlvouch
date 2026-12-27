# Test results

sqlvouch 0.1.0rc1, PostgreSQL 16.16, Python 3.14, psycopg 3.3.11. Written by `python benchmark/run.py`.

The script takes 44 correct queries on made-up data (three schemas: shop, HR and warehouse, and the nine practice databases). It breaks them mechanically, for example with a misspelled name, a missing comma or a value of another type. Most are tested twice: with the helpers and with plain psycopg.

Then it **really runs every one** to see whether it fails, always undoing the changes, and compares that with what `sqlvouch check` said. Some changes turn out to be harmless, so they count as working queries.

## Summary

| When run | Total | Error | Not sure | Pass |
|---|---|---|---|---|
| Fails | 3252 | 3188 | 40 | 24 |
| Works | 560 | 53 | 21 | 486 |

- **Caught:** 3188 of 3252 (98.0%) of the queries that fail.
- **Missed:** 24 fail but got a full pass. For 40 more, sqlvouch said it was not sure.
- **False alarms:** 53 of 560 (9.5%) of the queries that work got an error.
- **Hard cases written by hand** (40): 0 caught, 15 missed, 3 false alarms, 21 not sure, 1 rightly passed.

"Not sure" means partly checked, unchecked, or a warning.

**Do not read the first percentage as "finds 98% of all bugs".** Most of these are simple mistakes that PostgreSQL itself recognises. The hard cases below show what gets through.

## Why they were missed or wrongly reported

| Kind | Cause | Queries |
|---|---|---|
| Missed | The rows break a rule of the table (foreign key, unique, not empty) | 24 |
| False alarm | The value is declared `str` where a number is needed, but this text happened to be a number (`"5"`). Reported on purpose | 40 |
| False alarm | The declared result does not fit the column, but the rows that came back happened to fit | 13 |

## By kind of change

| Change | Fails when run | Caught | Not sure | Missed | Works when run | Not sure | False alarms |
|---|---|---|---|---|---|---|---|
| correct query | 0 | 0 | 0 | 0 | 88 | 2 | 0 |
| misspelled column | 572 | 572 | 0 | 0 | 0 | 0 | 0 |
| another column name | 1087 | 1069 | 10 | 8 | 193 | 3 | 0 |
| misspelled table | 246 | 246 | 0 | 0 | 2 | 0 | 0 |
| missing SQL word | 242 | 242 | 0 | 0 | 0 | 0 | 0 |
| missing comma or bracket | 230 | 230 | 0 | 0 | 24 | 0 | 0 |
| other value of the same type | 6 | 0 | 0 | 6 | 90 | 2 | 0 |
| other type of value | 360 | 322 | 28 | 10 | 114 | 2 | 40 |
| value missing | 82 | 82 | 0 | 0 | 0 | 0 | 0 |
| wrong value name | 41 | 41 | 0 | 0 | 0 | 0 | 0 |
| list with IN | 32 | 32 | 0 | 0 | 0 | 0 | 0 |
| value too many | 88 | 88 | 0 | 0 | 0 | 0 | 0 |
| wrong field type | 158 | 158 | 0 | 0 | 36 | 1 | 11 |
| field missing | 57 | 57 | 0 | 0 | 0 | 0 | 0 |
| field does not allow None | 12 | 10 | 2 | 0 | 13 | 11 | 2 |
| field too many | 29 | 29 | 0 | 0 | 0 | 0 | 0 |
| missing GROUP BY | 10 | 10 | 0 | 0 | 0 | 0 | 0 |

## Hard cases written by hand

Chosen because they are difficult, so this is not a fair sample of normal code.

| Case | When run | sqlvouch said | Verdict |
|---|---|---|---|
| division by zero | fails: DivisionByZero: division by zero | pass | **missed** |
| text that is not a date | fails: InvalidDatetimeFormat: invalid input syntax for type date: "soon" | :day is text, and only running the query shows whether it fits date | not sure |
| text that is not a value of the enum | fails: InvalidTextRepresentation: invalid input value for enum order_status: "lost" | :s is text, and only running the query shows whether it fits order_status | not sure |
| text that is not a date, plain psycopg | fails: InvalidDatetimeFormat: invalid input syntax for type date: "soon" | value 1 is text, and only running the query shows whether it fits date | not sure |
| number too large for the column | fails: NumericValueOutOfRange: integer out of range | pass | **missed** |
| NOT NULL column left out of INSERT | fails: NotNullViolation: null value in column "joined" of relation "customers" violates not-null constraint | pass | **missed** |
| None for a NOT NULL column | fails: NotNullViolation: null value in column "name" of relation "customers" violates not-null constraint | pass | **missed** |
| CHECK rule broken | fails: CheckViolation: new row for relation "order_lines" violates check constraint "order_lines_quantity_check" | pass | **missed** |
| missing parent row | fails: ForeignKeyViolation: insert or update on table "orders" violates foreign key constraint "orders_customer_id_fkey" | pass | **missed** |
| row that already exists | fails: UniqueViolation: duplicate key value violates unique constraint "order_lines_pkey" | pass | **missed** |
| no permission | fails: InsufficientPrivilege: permission denied for table customers | pass | **missed** |
| fetch_one finds several rows | fails: ResultError: fetch_one expects one row at most, but the query matched more than one row (12). Use fetch_all, or make the query more exact. The statement has already run: any changes it made are not saved yet. Undo them with conn.rollback(), or let this error leave the conn.transaction() block. | pass | **missed** |
| subquery gives several rows | fails: CardinalityViolation: more than one row returned by a subquery used as an expression | pass | **missed** |
| empty value inside a list | fails: field x holds a list with None in it | PostgreSQL does not say whether the lists in column "x" hold empty values or other lists; sqlvouch cannot tell whether column "x" can be empty, and Row.x does not allow None | not sure |
| query built while the program runs | fails: UndefinedColumn: column "nme" does not exist | the query is built while the program runs, so it cannot be read here | not sure |
| query kept on a class | fails: UndefinedColumn: column "nme" does not exist | the query is built while the program runs, so it cannot be read here | not sure |
| query passed to another function | fails: UndefinedColumn: column "nme" does not exist | the query is built while the program runs, so it cannot be read here | not sure |
| query in a database call with another name | fails: UndefinedColumn: column "nme" does not exist | the query was not found | not sure |
| ALTER on a missing table | fails: UndefinedTable: relation "custmers" does not exist | PostgreSQL does not check this kind of statement without running it | not sure |
| two statements in one text | fails: UndefinedColumn: column "nme" does not exist | several statements in one text cannot be checked | not sure |
| COPY from a missing column | fails: UndefinedColumn: column "nme" of relation "customers" does not exist | the query was not found | not sure |
| dict value | fails: ProgrammingError: cannot adapt type 'dict' using placeholder '%s' (format: AUTO) | UPDATE has no WHERE, so it changes every row; :d is dict, which psycopg cannot send as it is. Use Jsonb(...) from psycopg.types.json; the type of :d was not checked, because it depends on how your app sends a dict | not sure |
| value may be None | fails: AmbiguousParameter: could not determine data type of parameter $1 | this fails when :i is None. Write its type where it is first used: :i::int | not sure |
| LEFT JOIN undone by WHERE | runs, but not as meant | pass | **missed** |
| join condition forgotten | runs, but not as meant | pass | **missed** |
| wrong column with the same type | runs, but not as meant | pass | **missed** |
| NOT IN with empty values | runs, but not as meant | pass | **missed** |
| DELETE with a wrong WHERE | runs, but not as meant | pass | **missed** |
| DELETE with no WHERE | runs, but not as meant | DELETE has no WHERE, so it deletes every row | not sure |
| correct: str hint, but the text is a number | works | :i is str, but the query needs integer | **false alarm** |
| correct: hint of a changed argument | works | the type of :i was not checked, because the code here does not show it | not sure |
| correct: filter that can never be true | works | column "email" can be empty, but returns=str does not allow None | **false alarm** |
| correct: this customer has an email | works | column "email" can be empty, but returns=str does not allow None | **false alarm** |
| correct: app reads numeric as float | works | column "price" was not compared with Row.price, because your code changes how psycopg reads numeric (register_loader, case_0.py:16) | not sure |
| correct: app sends dict as jsonb | works | UPDATE has no WHERE, so it changes every row; :d is dict, which psycopg cannot send as it is. Use Jsonb(...) from psycopg.types.json; the type of :d was not checked, because it depends on how your app sends a dict | not sure |
| correct: temporary table | works | PostgreSQL does not check this kind of statement without running it; table "picked" is created by your own code, so it is not in this database yet | not sure |
| correct: table name from a list | works | the query is built while the program runs, so it cannot be read here | not sure |
| correct: value checked for None first | works | this fails when :i is None. Write its type where it is first used: :i::int | not sure |
| correct: percent, colons and quotes | works | pass | right |
| correct: ClientCursor | works | PostgreSQL cannot tell the type of value 1. Write its type where it is first used: %s::text. This may still be right, because your code uses ClientCursor (case_0.py:12) | not sure |

## Known limits

**sqlvouch cannot see these, and gives a full pass:**
- Anything that depends on the rows: broken table rules, duplicate rows, a number too large for its column, division by zero, `fetch_one` finding several rows.
- Whether your app has permission to run the query.
- Whether the query does what you meant, such as a forgotten join condition or a wrong `WHERE`.

**It says "not sure" or does not see the query at all:**
- Text sent to a date, uuid, enum or similar column.
- With plain psycopg, a value whose type is not visible in the code gets no remark, so its type is not checked.
- If any file in the project uses `psycopg.ClientCursor`: type errors in plain psycopg calls. If any file calls `register_loader`: the result columns of that type. sqlvouch cannot see which connection the setting ends up on. It does not see settings in skipped folders or installed packages.
- SQL built while the program runs, kept on a class, passed to another function, or kept in another file.
- `ALTER`, `CREATE` and other statements that PostgreSQL does not check without running them; several statements in one text.
- `COPY` through `cursor.copy()`, and calls through a renamed method (`run = cur.execute`), are not listed in the report at all.

**It can be wrong about correct code:**
- A `str` value holding a number, where a number is needed.
- Apps that change how psycopg sends a type (`register_dumper`). For `dict` you get a warning that may not apply.
- A column that can be empty in general, but never is for this query.

`# sqlvouch: ignore` silences a line that is wrongly reported.

**Not measured here:** asyncpg, other PostgreSQL versions, and real applications. All queries and data are made up.

## Every miss

| Database | Change | Query | Values | When run | sqlvouch said |
|---|---|---|---|---|---|
| shop | another column name (helper) | `UPDATE products SET id = stock - :amount WHERE id = :id RETURNING id, stock` | amount: int = 1, id: int = 2 | UniqueViolation: duplicate key value violates unique constraint "products_pkey" | pass |
| shop | another column name (psycopg) | `UPDATE products SET id = stock - %s WHERE id = %s RETURNING id, stock` | amount: int = 1, id: int = 2 | UniqueViolation: duplicate key value violates unique constraint "products_pkey" | pass |
| hr | another column name (helper) | `UPDATE employees SET id = salary * :factor, department_id = :id WHERE left_on IS NULL` | factor: Decimal = Decimal('1.1'), id: int = 2 | ForeignKeyViolation: update or delete on table "employees" violates foreign key constraint "employees_manager_id_fkey" on table "employees" | pass |
| hr | another column name (psycopg) | `UPDATE employees SET id = salary * %s, department_id = %s WHERE left_on IS NULL` | factor: Decimal = Decimal('1.1'), id: int = 2 | ForeignKeyViolation: update or delete on table "employees" violates foreign key constraint "employees_manager_id_fkey" on table "employees" | pass |
| hr | other value of the same type (helper) | `UPDATE employees SET salary = salary * :factor, department_id = :id WHERE left_on IS NULL` | factor: Decimal = Decimal('1.1'), id: int = 5 | ForeignKeyViolation: insert or update on table "employees" violates foreign key constraint "employees_department_id_fkey" | pass |
| hr | other value of the same type (psycopg) | `UPDATE employees SET salary = salary * %s, department_id = %s WHERE left_on IS NULL` | factor: Decimal = Decimal('1.1'), id: int = 5 | ForeignKeyViolation: insert or update on table "employees" violates foreign key constraint "employees_department_id_fkey" | pass |
| hr | another column name (helper) | `INSERT INTO absences (employee_id, ends, reason) VALUES (:id, :day, :reason)` | id: int = 2, day: date = datetime.date(2026, 2, 1), reason: str = 'ill' | NotNullViolation: null value in column "starts" of relation "absences" violates not-null constraint | pass |
| hr | another column name (psycopg) | `INSERT INTO absences (employee_id, ends, reason) VALUES (%s, %s, %s)` | id: int = 2, day: date = datetime.date(2026, 2, 1), reason: str = 'ill' | NotNullViolation: null value in column "starts" of relation "absences" violates not-null constraint | pass |
| warehouse | other type of value (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: int = 5, sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: int = 5, sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other value of the same type (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: str = 'abc', sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other value of the same type (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: str = 'abc', sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other value of the same type (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: str = '5', sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other value of the same type (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: str = '5', sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: bool = True, sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: bool = True, sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: date = datetime.date(2026, 1, 1), sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: date = datetime.date(2026, 1, 1), sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: Decimal = Decimal('1.5'), sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: Decimal = Decimal('1.5'), sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: list[int] = [1], sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | other type of value (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: list[int] = [1], sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: int = 5 | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | another column name (helper) | `UPDATE stock SET place_code = now() WHERE place_code = :code RETURNING place_code, counted_at` | code: str = 'A1' | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |
| warehouse | another column name (psycopg) | `UPDATE stock SET place_code = now() WHERE place_code = %s RETURNING place_code, counted_at` | code: str = 'A1' | ForeignKeyViolation: insert or update on table "stock" violates foreign key constraint "stock_place_code_fkey" | pass |

## Every false alarm

| Database | Change | Query | Values | When run | sqlvouch said |
|---|---|---|---|---|---|
| shop | other type of value (helper) | `SELECT id, name, email FROM customers WHERE id = :id` | id: str = '5' | works | :id is str, but the query needs integer |
| shop | other type of value (psycopg) | `SELECT id, name, email FROM customers WHERE id = %s` | id: str = '5' | works | value 1 is str, but the query needs integer |
| shop | field does not allow None (helper) | `SELECT id, name, email FROM customers WHERE id = :id` | id: int = 2 | works | column "email" can be empty, but Row.email does not allow None |
| shop | other type of value (helper) | `SELECT id, title FROM products WHERE price > :low AND price < :high ORDER BY price` | low: str = '5', high: int = 9 | works | :low is str, but the query needs numeric |
| shop | other type of value (psycopg) | `SELECT id, title FROM products WHERE price > %s AND price < %s ORDER BY price` | low: str = '5', high: int = 9 | works | value 1 is str, but the query needs numeric |
| shop | other type of value (helper) | `SELECT id, title FROM products WHERE price > :low AND price < :high ORDER BY price` | low: Decimal = Decimal('1'), high: str = '5' | works | :high is str, but the query needs numeric |
| shop | other type of value (psycopg) | `SELECT id, title FROM products WHERE price > %s AND price < %s ORDER BY price` | low: Decimal = Decimal('1'), high: str = '5' | works | value 2 is str, but the query needs numeric |
| shop | other type of value (helper) | `UPDATE products SET stock = stock - :amount WHERE id = :id RETURNING id, stock` | amount: str = '5', id: int = 2 | works | :amount is str, but the query needs integer |
| shop | other type of value (psycopg) | `UPDATE products SET stock = stock - %s WHERE id = %s RETURNING id, stock` | amount: str = '5', id: int = 2 | works | value 1 is str, but the query needs integer |
| shop | other type of value (helper) | `UPDATE products SET stock = stock - :amount WHERE id = :id RETURNING id, stock` | amount: int = 1, id: str = '5' | works | :id is str, but the query needs integer |
| shop | other type of value (psycopg) | `UPDATE products SET stock = stock - %s WHERE id = %s RETURNING id, stock` | amount: int = 1, id: str = '5' | works | value 2 is str, but the query needs integer |
| shop | other type of value (helper) | `DELETE FROM order_lines WHERE order_id = :id RETURNING product_id` | id: str = '5' | works | :id is str, but the query needs integer |
| shop | other type of value (psycopg) | `DELETE FROM order_lines WHERE order_id = %s RETURNING product_id` | id: str = '5' | works | value 1 is str, but the query needs integer |
| shop | other type of value (helper) | `WITH big AS (SELECT order_id, sum(quantity) AS amount FROM order_lines GROUP BY order_id) SELECT o.id, b.amount FROM orders o LEFT JOIN big b ON b.order_id = o.id WHERE o.customer_id = :id` | id: str = '5' | works | :id is str, but the query needs integer |
| shop | other type of value (psycopg) | `WITH big AS (SELECT order_id, sum(quantity) AS amount FROM order_lines GROUP BY order_id) SELECT o.id, b.amount FROM orders o LEFT JOIN big b ON b.order_id = o.id WHERE o.customer_id = %s` | id: str = '5' | works | value 1 is str, but the query needs integer |
| shop | other type of value (helper) | `SELECT id, title, row_number() OVER (ORDER BY price DESC) AS place FROM products LIMIT :n` | n: str = '5' | works | :n is str, but the query needs bigint |
| shop | other type of value (psycopg) | `SELECT id, title, row_number() OVER (ORDER BY price DESC) AS place FROM products LIMIT %s` | n: str = '5' | works | value 1 is str, but the query needs bigint |
| hr | other type of value (helper) | `SELECT e.first_name, m.first_name AS manager FROM employees e LEFT JOIN employees m ON m.id = e.manager_id WHERE e.id = :id` | id: str = '5' | works | :id is str, but the query needs integer |
| hr | other type of value (psycopg) | `SELECT e.first_name, m.first_name AS manager FROM employees e LEFT JOIN employees m ON m.id = e.manager_id WHERE e.id = %s` | id: str = '5' | works | value 1 is str, but the query needs integer |
| hr | wrong field type (helper) | `SELECT e.first_name, m.first_name AS manager FROM employees e LEFT JOIN employees m ON m.id = e.manager_id WHERE e.id = :id` | id: int = 1 | works | sqlvouch cannot tell whether column "first_name" can be empty, and Row.first_name does not allow None; column "manager" arrives as str (text), but Row.manager is int |
| hr | wrong field type (helper) | `SELECT e.first_name, m.first_name AS manager FROM employees e LEFT JOIN employees m ON m.id = e.manager_id WHERE e.id = :id` | id: int = 1 | works | sqlvouch cannot tell whether column "first_name" can be empty, and Row.first_name does not allow None; column "manager" arrives as str (text), but Row.manager is float |
| hr | wrong field type (helper) | `SELECT e.first_name, m.first_name AS manager FROM employees e LEFT JOIN employees m ON m.id = e.manager_id WHERE e.id = :id` | id: int = 1 | works | sqlvouch cannot tell whether column "first_name" can be empty, and Row.first_name does not allow None; column "manager" arrives as str (text), but Row.manager is date |
| hr | other type of value (helper) | `SELECT d.title, avg(e.salary) AS average FROM departments d JOIN employees e ON e.department_id = d.id GROUP BY d.title HAVING count(*) > :least` | least: str = '5' | works | :least is str, but the query needs bigint |
| hr | other type of value (psycopg) | `SELECT d.title, avg(e.salary) AS average FROM departments d JOIN employees e ON e.department_id = d.id GROUP BY d.title HAVING count(*) > %s` | least: str = '5' | works | value 1 is str, but the query needs bigint |
| hr | other type of value (helper) | `SELECT id, first_name FROM current_staff WHERE department_id = :id` | id: str = '5' | works | :id is str, but the query needs integer |
| hr | other type of value (psycopg) | `SELECT id, first_name FROM current_staff WHERE department_id = %s` | id: str = '5' | works | value 1 is str, but the query needs integer |
| hr | other type of value (helper) | `SELECT first_name FROM employees WHERE id NOT IN (SELECT employee_id FROM absences) AND salary BETWEEN :low AND :high` | low: str = '5', high: float = 9999.5 | works | :low is str, but the query needs numeric |
| hr | other type of value (psycopg) | `SELECT first_name FROM employees WHERE id NOT IN (SELECT employee_id FROM absences) AND salary BETWEEN %s AND %s` | low: str = '5', high: float = 9999.5 | works | value 1 is str, but the query needs numeric |
| hr | other type of value (helper) | `SELECT first_name FROM employees WHERE id NOT IN (SELECT employee_id FROM absences) AND salary BETWEEN :low AND :high` | low: int = 1, high: str = '5' | works | :high is str, but the query needs numeric |
| hr | other type of value (psycopg) | `SELECT first_name FROM employees WHERE id NOT IN (SELECT employee_id FROM absences) AND salary BETWEEN %s AND %s` | low: int = 1, high: str = '5' | works | value 2 is str, but the query needs numeric |
| hr | other type of value (helper) | `UPDATE employees SET salary = salary * :factor, department_id = :id WHERE left_on IS NULL` | factor: str = '5', id: int = 2 | works | :factor is str, but the query needs numeric |
| hr | other type of value (psycopg) | `UPDATE employees SET salary = salary * %s, department_id = %s WHERE left_on IS NULL` | factor: str = '5', id: int = 2 | works | value 1 is str, but the query needs numeric |
| hr | other type of value (helper) | `INSERT INTO absences (employee_id, starts, reason) VALUES (:id, :day, :reason)` | id: str = '5', day: date = datetime.date(2026, 2, 1), reason: str = 'ill' | works | :id is str, but the query needs integer |
| hr | other type of value (psycopg) | `INSERT INTO absences (employee_id, starts, reason) VALUES (%s, %s, %s)` | id: str = '5', day: date = datetime.date(2026, 2, 1), reason: str = 'ill' | works | value 1 is str, but the query needs integer |
| warehouse | field does not allow None (helper) | `SELECT code, zone, max_weight FROM places WHERE code = :code` | code: str = 'A2' | works | column "zone" can be empty, but Row.zone does not allow None |
| warehouse | wrong field type (helper) | `SELECT sku, label, weight FROM items WHERE sku = :sku` | sku: UUID = UUID('00000000-0000-0000-0000-000000000001') | works | column "weight" arrives as Decimal (numeric), but Row.weight is str |
| warehouse | wrong field type (helper) | `SELECT sku, label, weight FROM items WHERE sku = :sku` | sku: UUID = UUID('00000000-0000-0000-0000-000000000001') | works | column "weight" arrives as Decimal (numeric), but Row.weight is int |
| warehouse | wrong field type (helper) | `SELECT sku, label, weight FROM items WHERE sku = :sku` | sku: UUID = UUID('00000000-0000-0000-0000-000000000001') | works | column "weight" arrives as Decimal (numeric), but Row.weight is float |
| warehouse | wrong field type (helper) | `SELECT sku, label, weight FROM items WHERE sku = :sku` | sku: UUID = UUID('00000000-0000-0000-0000-000000000001') | works | column "weight" arrives as Decimal (numeric), but Row.weight is date |
| warehouse | other type of value (helper) | `SELECT i.label, s.amount, s.counted_at FROM stock s JOIN items i USING (sku) WHERE s.amount >= :least` | least: str = '5' | works | :least is str, but the query needs integer |
| warehouse | other type of value (psycopg) | `SELECT i.label, s.amount, s.counted_at FROM stock s JOIN items i USING (sku) WHERE s.amount >= %s` | least: str = '5' | works | value 1 is str, but the query needs integer |
| warehouse | wrong field type (helper) | `SELECT id, took FROM moves WHERE to_place = :code AND from_place IS NULL` | code: str = 'A1' | works | column "took" arrives as timedelta (interval), but Row.took is str |
| warehouse | wrong field type (helper) | `SELECT id, took FROM moves WHERE to_place = :code AND from_place IS NULL` | code: str = 'A1' | works | column "took" arrives as timedelta (interval), but Row.took is int |
| warehouse | wrong field type (helper) | `SELECT id, took FROM moves WHERE to_place = :code AND from_place IS NULL` | code: str = 'A1' | works | column "took" arrives as timedelta (interval), but Row.took is float |
| warehouse | wrong field type (helper) | `SELECT id, took FROM moves WHERE to_place = :code AND from_place IS NULL` | code: str = 'A1' | works | column "took" arrives as timedelta (interval), but Row.took is date |
| warehouse | other type of value (helper) | `INSERT INTO stock (place_code, sku, amount) VALUES (:code, :sku, :amount) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: str = 'A1', sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: str = '5' | works | :amount is str, but the query needs integer |
| warehouse | other type of value (psycopg) | `INSERT INTO stock (place_code, sku, amount) VALUES (%s, %s, %s) ON CONFLICT (place_code, sku) DO UPDATE SET amount = stock.amount + excluded.amount RETURNING amount` | code: str = 'A1', sku: UUID = UUID('00000000-0000-0000-0000-000000000001'), amount: str = '5' | works | value 3 is str, but the query needs integer |
| warehouse | other type of value (helper) | `SELECT label FROM items i WHERE EXISTS (SELECT 1 FROM moves m WHERE m.sku = i.sku AND m.amount > :least)` | least: str = '5' | works | :least is str, but the query needs integer |
| warehouse | other type of value (psycopg) | `SELECT label FROM items i WHERE EXISTS (SELECT 1 FROM moves m WHERE m.sku = i.sku AND m.amount > %s)` | least: str = '5' | works | value 1 is str, but the query needs integer |
| warehouse | other type of value (helper) | `DELETE FROM moves WHERE amount < :most` | most: str = '5' | works | :most is str, but the query needs integer |
| warehouse | other type of value (psycopg) | `DELETE FROM moves WHERE amount < %s` | most: str = '5' | works | value 1 is str, but the query needs integer |
| sv_online_store | other type of value (helper) | `SELECT o.id, i.quantity * i.unit_price AS total FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.id > :id LIMIT 5` | id: str = '5' | works | :id is str, but the query needs bigint |
| sv_online_store | other type of value (psycopg) | `SELECT o.id, i.quantity * i.unit_price AS total FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.id > %s LIMIT 5` | id: str = '5' | works | value 1 is str, but the query needs bigint |
