-- Story: an old museum catalogue built decades ago and never cleaned up.
-- Stresses: quoted Mixed Case names, a column called "order", no primary key, loose text types.
CREATE TABLE "Artefact" (
  "ArtefactNo" integer PRIMARY KEY,
  "Title"      text,
  "Year Found" text,
  "order"      integer,
  "GalleryRef" text,
  "Value_INR"  money
);
CREATE TABLE "Gallery" (
  "Ref"    text PRIMARY KEY,
  "Floor"  integer,
  "Closed" char(1) DEFAULT 'N'
);
CREATE TABLE movement_log (          -- deliberately has no primary key
  "ArtefactNo" integer,
  moved_from   text,
  moved_to     text,
  moved_on     timestamp,
  remarks      text
);
CREATE TABLE loan_out (
  "ArtefactNo" integer REFERENCES "Artefact",
  borrower     text NOT NULL,
  period       daterange NOT NULL,
  EXCLUDE USING gist (period WITH &&, int4range("ArtefactNo","ArtefactNo",'[]') WITH &&)
);
INSERT INTO "Gallery" SELECT 'G' || g, g % 3, CASE WHEN g = 4 THEN 'Y' ELSE 'N' END FROM generate_series(1,8) g;
INSERT INTO "Artefact"
SELECT g, CASE WHEN g % 17 = 0 THEN NULL ELSE 'Object ' || g END,
       (ARRAY['1911','c. 1930','unknown','1987',NULL])[1 + g % 5], g % 50,
       CASE WHEN g % 23 = 0 THEN 'G99' ELSE 'G' || (1 + g % 8) END, (g * 1250)::numeric::money
FROM generate_series(1,600) g;
INSERT INTO movement_log SELECT 1 + g % 600, 'G' || (1 + g % 8), 'G' || (1 + (g+3) % 8), timestamp '2001-01-01' + g * interval '9 days', NULL FROM generate_series(1,900) g;
INSERT INTO loan_out VALUES (1,'City Art House',daterange('2026-01-01','2026-04-01')),(2,'University Hall',daterange('2026-02-01','2026-03-01'));
