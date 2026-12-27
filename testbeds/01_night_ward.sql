-- Story: a hospital emergency ward on the night shift.
-- Stresses: enum types, CHECK rules, NULLs that mean "not yet", a view.
CREATE TYPE triage_level AS ENUM ('red','orange','yellow','green');
CREATE TABLE patient (
  patient_id  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  full_name   text NOT NULL,
  birth_date  date,
  blood_group char(3) CHECK (blood_group IN ('A+','A-','B+','B-','O+','O-','AB+','AB-'))
);
CREATE TABLE bed (
  bed_code text PRIMARY KEY,
  ward     text NOT NULL,
  in_service boolean NOT NULL DEFAULT true
);
CREATE TABLE admission (
  admission_id  bigserial PRIMARY KEY,
  patient_id    integer NOT NULL REFERENCES patient,
  bed_code      text REFERENCES bed,
  triage        triage_level NOT NULL,
  arrived_at    timestamptz NOT NULL,
  discharged_at timestamptz,
  CHECK (discharged_at IS NULL OR discharged_at >= arrived_at)
);
CREATE TABLE vital_reading (
  admission_id bigint NOT NULL REFERENCES admission ON DELETE CASCADE,
  taken_at     timestamptz NOT NULL,
  pulse        smallint CHECK (pulse BETWEEN 20 AND 260),
  temp_c       numeric(4,1),
  PRIMARY KEY (admission_id, taken_at)
);
CREATE VIEW waiting_for_bed AS
  SELECT a.admission_id, p.full_name, a.triage, a.arrived_at
  FROM admission a JOIN patient p USING (patient_id)
  WHERE a.bed_code IS NULL AND a.discharged_at IS NULL;

INSERT INTO patient (full_name, birth_date, blood_group)
SELECT 'Patient ' || g, CASE WHEN g % 9 = 0 THEN NULL ELSE date '1945-01-01' + g*137 END,
       (ARRAY['A+','B+','O+','O-','AB+',NULL])[1 + g % 6]
FROM generate_series(1,200) g;
INSERT INTO bed SELECT 'B' || g, (ARRAY['resus','acute','observation'])[1 + g % 3], g % 11 <> 0 FROM generate_series(1,30) g;
INSERT INTO admission (patient_id, bed_code, triage, arrived_at, discharged_at)
SELECT 1 + g % 200, CASE WHEN g % 7 = 0 THEN NULL ELSE 'B' || (1 + g % 30) END,
       (enum_range(NULL::triage_level))[1 + g % 4],
       timestamptz '2026-11-01 20:00+05:30' + g * interval '97 minutes',
       CASE WHEN g % 5 = 0 THEN NULL ELSE timestamptz '2026-11-02 02:00+05:30' + g * interval '97 minutes' END
FROM generate_series(1,400) g;
INSERT INTO vital_reading
SELECT a.admission_id, a.arrived_at + n * interval '30 minutes', 60 + (a.admission_id*n) % 70, 36 + ((a.admission_id+n) % 30)/10.0
FROM admission a, generate_series(1,3) n;
