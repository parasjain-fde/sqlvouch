-- Story: a small bank's accounts and transactions.
-- Stresses: money, a second schema for audit, identity columns, partial index, large history.
CREATE SCHEMA audit;
CREATE TABLE branch (ifsc char(11) PRIMARY KEY, city text NOT NULL);
CREATE TABLE client (
  client_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  full_name text NOT NULL,
  kyc_done  boolean NOT NULL DEFAULT false
);
CREATE TABLE account (
  account_no bigint PRIMARY KEY,
  client_id  integer NOT NULL REFERENCES client,
  ifsc       char(11) NOT NULL REFERENCES branch,
  kind       text NOT NULL CHECK (kind IN ('savings','current','loan')),
  balance    numeric(14,2) NOT NULL DEFAULT 0,
  closed_on  date,
  CHECK (kind = 'loan' OR balance >= 0)
);
CREATE TABLE txn (
  txn_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  account_no bigint NOT NULL REFERENCES account,
  amount     numeric(14,2) NOT NULL CHECK (amount <> 0),
  made_at    timestamptz NOT NULL DEFAULT now(),
  reference  uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
  note       varchar(80)
);
CREATE INDEX txn_recent ON txn (account_no, made_at DESC);
CREATE UNIQUE INDEX one_open_savings ON account (client_id) WHERE kind='savings' AND closed_on IS NULL;
CREATE TABLE audit.change_log (
  log_id bigserial PRIMARY KEY,
  table_name text NOT NULL,
  row_key text NOT NULL,
  old_value jsonb,
  new_value jsonb,
  changed_by name NOT NULL DEFAULT current_user,
  changed_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO branch SELECT 'FAKE000'||lpad(g::text,4,'0'), (ARRAY['Pune','Surat','Nagpur'])[1+g%3] FROM generate_series(1,12) g;
INSERT INTO client (full_name,kyc_done) SELECT 'Client '||g, g%9<>0 FROM generate_series(1,1000) g;
INSERT INTO account SELECT 90000000+g, 1+(g-1)%1000, 'FAKE000'||lpad((1+g%12)::text,4,'0'),
  CASE WHEN g<=1000 THEN 'savings' WHEN g%2=0 THEN 'current' ELSE 'loan' END,
  CASE WHEN g>1000 AND g%2=1 THEN -((g*91)%500000) ELSE (g*7919)%300000 END,
  CASE WHEN g%53=0 THEN date '2026-03-31' END
FROM generate_series(1,1400) g;
INSERT INTO txn (account_no,amount,made_at,note)
SELECT 90000000+1+g%1400, CASE WHEN g%2=0 THEN 100+g%9000 ELSE -(50+g%4000) END,
       timestamptz '2025-01-01'+g*interval '13 minutes', CASE WHEN g%20=0 THEN 'UPI transfer' END
FROM generate_series(1,40000) g;
