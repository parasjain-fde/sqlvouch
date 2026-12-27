-- Prices in paise, payment methods in a table, phones in a table, a clearer address column, and every order needs a channel.
ALTER TABLE products ADD COLUMN price_paise bigint;
UPDATE products SET price_paise = price * 100;
ALTER TABLE products ALTER COLUMN price_paise SET NOT NULL, DROP COLUMN price;
CREATE TABLE payment_methods (id serial PRIMARY KEY, name text NOT NULL UNIQUE);
INSERT INTO payment_methods (name) SELECT DISTINCT method FROM payments ORDER BY 1;
ALTER TABLE payments ADD COLUMN method_id integer REFERENCES payment_methods;
UPDATE payments SET method_id = m.id FROM payment_methods m WHERE m.name = payments.method;
ALTER TABLE payments ALTER COLUMN method_id SET NOT NULL, DROP COLUMN method;
CREATE TABLE customer_phones (customer_id bigint NOT NULL REFERENCES customers ON DELETE CASCADE, phone text NOT NULL, PRIMARY KEY (customer_id, phone));
INSERT INTO customer_phones SELECT id, phone FROM customers WHERE phone IS NOT NULL;
ALTER TABLE customers DROP COLUMN phone;
ALTER TABLE addresses RENAME COLUMN pincode TO postal_code;
ALTER TABLE orders ADD COLUMN channel text;
UPDATE orders SET channel = 'web';
ALTER TABLE orders ALTER COLUMN channel SET NOT NULL;
