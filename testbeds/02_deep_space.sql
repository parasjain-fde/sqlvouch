-- Story: a small agency listening to its space probes.
-- Stresses: partitioned table, JSONB, arrays, huge numbers, a materialized view.
CREATE SCHEMA mission;
CREATE SCHEMA ground;
CREATE TABLE mission.probe (
  probe_code  varchar(8) PRIMARY KEY,
  launched_on date NOT NULL,
  instruments text[] NOT NULL DEFAULT '{}',
  distance_km numeric(20,0) NOT NULL
);
CREATE TABLE ground.dish (
  dish_id   smallint PRIMARY KEY,
  site      text NOT NULL UNIQUE,
  metres    real NOT NULL
);
CREATE TABLE mission.telemetry (
  probe_code  varchar(8) NOT NULL REFERENCES mission.probe,
  received_at timestamp NOT NULL,
  dish_id     smallint REFERENCES ground.dish,
  signal_db   double precision NOT NULL,
  payload     jsonb NOT NULL,
  raw_frame   bytea
) PARTITION BY RANGE (received_at);
CREATE TABLE mission.telemetry_2025 PARTITION OF mission.telemetry FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');
CREATE TABLE mission.telemetry_2026 PARTITION OF mission.telemetry FOR VALUES FROM ('2026-01-01') TO ('2027-01-01');
CREATE INDEX ON mission.telemetry (probe_code, received_at);

INSERT INTO mission.probe VALUES
 ('AKASH-1','2019-03-14','{camera,magnetometer}',2400000000),
 ('VARUNA','2021-08-02','{radar}',780000000),
 ('TARA-X','2024-01-20','{}',91000000);
INSERT INTO ground.dish VALUES (1,'Ladakh',32),(2,'Atacama',34.5),(3,'Canberra',70);
INSERT INTO mission.telemetry
SELECT (ARRAY['AKASH-1','VARUNA','TARA-X'])[1 + g % 3], timestamp '2025-02-01' + g * interval '7 hours',
       CASE WHEN g % 13 = 0 THEN NULL ELSE 1 + g % 3 END, -140 - (g % 40)/2.0,
       jsonb_build_object('temp_k', 80 + g % 50, 'mode', (ARRAY['cruise','science','safe'])[1 + g % 3]),
       decode(md5(g::text),'hex')
FROM generate_series(1,2000) g;
CREATE MATERIALIZED VIEW mission.daily_signal AS
  SELECT probe_code, received_at::date AS day, avg(signal_db) AS avg_db, count(*) AS frames
  FROM mission.telemetry GROUP BY 1,2;
CREATE TABLE mission.telemetry_2027 PARTITION OF mission.telemetry FOR VALUES FROM ('2027-01-01') TO ('2028-01-01');
