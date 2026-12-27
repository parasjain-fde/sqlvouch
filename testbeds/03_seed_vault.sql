-- Story: a village seed vault that lends seeds and expects more back.
-- Stresses: custom domain and composite types, generated column, self-reference, ranges.
CREATE DOMAIN grams AS numeric(10,2) CHECK (VALUE >= 0);
CREATE TYPE place AS (village text, district text);
CREATE TABLE variety (
  variety_id  serial PRIMARY KEY,
  local_name  text NOT NULL,
  crop        text NOT NULL,
  descended_from integer REFERENCES variety,
  sowing_days int4range NOT NULL,
  UNIQUE (local_name, crop)
);
CREATE TABLE keeper (
  keeper_id serial PRIMARY KEY,
  name      text NOT NULL,
  home      place NOT NULL,
  phone     text UNIQUE
);
CREATE TABLE loan (
  loan_id     serial PRIMARY KEY,
  variety_id  integer NOT NULL REFERENCES variety,
  keeper_id   integer NOT NULL REFERENCES keeper,
  lent        grams NOT NULL,
  returned    grams,
  lent_on     date NOT NULL DEFAULT current_date,
  season      text NOT NULL CHECK (season IN ('kharif','rabi','zaid')),
  multiplied  numeric GENERATED ALWAYS AS (returned / NULLIF(lent,0)) STORED
);

INSERT INTO variety (local_name, crop, descended_from, sowing_days)
SELECT 'Variety ' || g, (ARRAY['rice','millet','pulse','gourd'])[1 + g % 4],
       CASE WHEN g > 5 THEN 1 + g % 5 END, int4range(150 + g, 180 + g)
FROM generate_series(1,40) g;
INSERT INTO keeper (name, home, phone)
SELECT 'Keeper ' || g, ROW('Village ' || g % 8, (ARRAY['Pune','Satara','Nashik'])[1 + g % 3])::place,
       CASE WHEN g % 4 = 0 THEN NULL ELSE 'fake-' || g END
FROM generate_series(1,60) g;
INSERT INTO loan (variety_id, keeper_id, lent, returned, lent_on, season)
SELECT 1 + g % 40, 1 + g % 60, 50 + g % 200, CASE WHEN g % 3 = 0 THEN NULL ELSE (50 + g % 200) * 1.5 END,
       date '2025-06-01' + g, (ARRAY['kharif','rabi','zaid'])[1 + g % 3]
FROM generate_series(1,300) g;
