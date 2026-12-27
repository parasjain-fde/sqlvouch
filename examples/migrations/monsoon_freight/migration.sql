-- Delays become whole minutes, weights become kilograms, flood risk gets levels, and insurance may not be empty.
ALTER TABLE halt ALTER COLUMN delay DROP DEFAULT;
ALTER TABLE halt ALTER COLUMN delay TYPE integer USING (extract(epoch FROM delay) / 60)::integer;
ALTER TABLE halt ALTER COLUMN delay SET DEFAULT 0;
ALTER TABLE wagon_load ADD COLUMN weight_kg integer;
UPDATE wagon_load SET weight_kg = tonnes * 1000, insured = coalesce(insured, false);
ALTER TABLE wagon_load ALTER COLUMN weight_kg SET NOT NULL, ALTER COLUMN insured SET NOT NULL, ALTER COLUMN insured SET DEFAULT false, DROP COLUMN tonnes;
ALTER TABLE station ADD COLUMN flood_risk text NOT NULL DEFAULT 'low' CHECK (flood_risk IN ('low','high'));
UPDATE station SET flood_risk = 'high' WHERE flood_prone;
ALTER TABLE station DROP COLUMN flood_prone;
