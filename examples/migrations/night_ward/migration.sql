-- Wards get their own table, one name column is renamed, and a triage level is renamed.
CREATE TABLE ward (ward_id serial PRIMARY KEY, name text NOT NULL UNIQUE);
INSERT INTO ward (name) SELECT DISTINCT ward FROM bed ORDER BY 1;
ALTER TABLE bed ADD COLUMN ward_id integer REFERENCES ward;
UPDATE bed SET ward_id = w.ward_id FROM ward w WHERE w.name = bed.ward;
ALTER TABLE bed ALTER COLUMN ward_id SET NOT NULL, DROP COLUMN ward;
ALTER TABLE patient RENAME COLUMN full_name TO name;
ALTER TYPE triage_level RENAME VALUE 'red' TO 'immediate';
