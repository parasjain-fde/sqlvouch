-- The home is split into two columns, weights say their unit, and a season is renamed.
ALTER TABLE keeper ADD COLUMN village text, ADD COLUMN district text;
UPDATE keeper SET village = (home).village, district = (home).district;
ALTER TABLE keeper ALTER COLUMN village SET NOT NULL, ALTER COLUMN district SET NOT NULL, DROP COLUMN home;
DROP TYPE place;
ALTER TABLE loan RENAME COLUMN lent TO lent_grams;
ALTER TABLE loan RENAME COLUMN returned TO returned_grams;
ALTER TABLE loan DROP CONSTRAINT loan_season_check;
UPDATE loan SET season = 'summer' WHERE season = 'zaid';
ALTER TABLE loan ADD CONSTRAINT loan_season_check CHECK (season IN ('kharif','rabi','summer'));
