-- The two-table test database from section 5 of the brief. Made-up data.
DROP TABLE IF EXISTS orders, users;
CREATE TABLE users (id serial PRIMARY KEY, name text NOT NULL, email text);
CREATE TABLE orders (id serial PRIMARY KEY, user_id int NOT NULL REFERENCES users, total numeric NOT NULL);
INSERT INTO users (name, email) VALUES ('Asha', 'asha@example.com'), ('Ravi', NULL), ('Meera', 'meera@example.com');
INSERT INTO orders (user_id, total) VALUES (1, 250.00), (1, 99.50), (3, 1200.00);
