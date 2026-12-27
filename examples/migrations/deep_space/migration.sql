-- Distances and instruments get their own tables, the mode leaves the JSON, and a dish column is renamed.
CREATE TABLE mission.probe_position (
  probe_code varchar(8) NOT NULL REFERENCES mission.probe,
  measured_on date NOT NULL,
  distance_km numeric(20,0) NOT NULL,
  PRIMARY KEY (probe_code, measured_on)
);
INSERT INTO mission.probe_position SELECT probe_code, date '2026-12-01', distance_km FROM mission.probe;
CREATE TABLE mission.instrument (probe_code varchar(8) NOT NULL REFERENCES mission.probe, name text NOT NULL, PRIMARY KEY (probe_code, name));
INSERT INTO mission.instrument SELECT probe_code, unnest(instruments) FROM mission.probe;
ALTER TABLE mission.probe DROP COLUMN distance_km, DROP COLUMN instruments;
ALTER TABLE mission.telemetry ADD COLUMN mode text;
UPDATE mission.telemetry SET mode = payload->>'mode', payload = payload - 'mode';
ALTER TABLE mission.telemetry ALTER COLUMN mode SET NOT NULL;
ALTER TABLE ground.dish RENAME COLUMN metres TO diameter_m;
