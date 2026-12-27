-- Story: an ordinary online shop with customers, products and orders.
-- Stresses: the everyday joins, order totals, stock that must not go negative, a plural table name.
CREATE TABLE customers (
  id         bigserial PRIMARY KEY,
  name       text NOT NULL,
  email      text NOT NULL,
  phone      text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX customers_email_lower ON customers (lower(email));
CREATE TABLE addresses (
  id          bigserial PRIMARY KEY,
  customer_id bigint NOT NULL REFERENCES customers ON DELETE CASCADE,
  city        text NOT NULL,
  pincode     char(6) NOT NULL,
  is_default  boolean NOT NULL DEFAULT false
);
CREATE TABLE categories (id serial PRIMARY KEY, parent_id integer REFERENCES categories, name text NOT NULL);
CREATE TABLE products (
  id          serial PRIMARY KEY,
  sku         varchar(20) NOT NULL UNIQUE,
  name        text NOT NULL,
  category_id integer REFERENCES categories,
  price       numeric(10,2) NOT NULL CHECK (price >= 0),
  stock       integer NOT NULL DEFAULT 0 CHECK (stock >= 0)
);
CREATE TABLE orders (
  id          bigserial PRIMARY KEY,
  customer_id bigint NOT NULL REFERENCES customers,
  address_id  bigint REFERENCES addresses,
  status      text NOT NULL DEFAULT 'new' CHECK (status IN ('new','paid','shipped','delivered','cancelled')),
  ordered_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE order_items (
  order_id   bigint REFERENCES orders ON DELETE CASCADE,
  product_id integer REFERENCES products,
  quantity   integer NOT NULL CHECK (quantity > 0),
  unit_price numeric(10,2) NOT NULL,
  PRIMARY KEY (order_id, product_id)
);
CREATE TABLE payments (
  id       bigserial PRIMARY KEY,
  order_id bigint NOT NULL REFERENCES orders,
  amount   numeric(10,2) NOT NULL,
  method   text NOT NULL,
  paid_at  timestamptz
);

-- customers are created in 2025, before the first order on 2026-01-01
INSERT INTO customers (name,email,phone,created_at) SELECT 'Customer '||g, 'buyer'||g||'@example.com', CASE WHEN g%5<>0 THEN 'fake-'||g END, timestamptz '2025-01-01'+g*interval '4 hours' FROM generate_series(1,2000) g;
INSERT INTO addresses (customer_id,city,pincode,is_default) SELECT g, (ARRAY['Pune','Indore','Jaipur','Kochi'])[1+g%4], lpad((400000+g%999)::text,6,'0'), true FROM generate_series(1,2000) g;
INSERT INTO categories (parent_id,name) VALUES (NULL,'Home'),(NULL,'Electronics'),(1,'Kitchen'),(2,'Audio');
INSERT INTO products (sku,name,category_id,price,stock) SELECT 'SKU-'||g, 'Product '||g, CASE WHEN g%29=0 THEN NULL ELSE 1+g%4 END, 49+(g*37)%5000, g%120 FROM generate_series(1,300) g;
INSERT INTO orders (customer_id,address_id,status,ordered_at)
SELECT 1+g%1900, 1+g%1900, (ARRAY['new','paid','shipped','delivered','cancelled'])[1+g%5], timestamptz '2026-01-01'+g*interval '1 hour'
FROM generate_series(1,8000) g;
INSERT INTO order_items SELECT o, 1+(o+n*17)%300, 1+(o+n)%4, 49+((1+(o+n*17)%300)*37)%5000 FROM generate_series(1,8000) o, generate_series(1,3) n;
INSERT INTO payments (order_id,amount,method,paid_at)
SELECT o.id, sum(i.quantity*i.unit_price), (ARRAY['upi','card','cod'])[1+(o.id%3)::int], o.ordered_at
FROM orders o JOIN order_items i ON i.order_id=o.id WHERE o.status IN ('paid','shipped','delivered') GROUP BY o.id;
CREATE INDEX ON addresses (customer_id);
CREATE INDEX ON orders (customer_id);
CREATE INDEX ON orders (ordered_at);
CREATE INDEX ON order_items (product_id);
CREATE INDEX ON payments (order_id);
