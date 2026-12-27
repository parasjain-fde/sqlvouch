-- Story: an ordinary company's employee records.
-- Stresses: manager links, soft delete, salary history by date, many-to-many, a view.
CREATE TABLE department (
  department_id serial PRIMARY KEY,
  name text NOT NULL UNIQUE
);
CREATE TABLE employee (
  employee_id   serial PRIMARY KEY,
  first_name    text NOT NULL,
  last_name     text NOT NULL,
  email         text NOT NULL UNIQUE,
  department_id integer REFERENCES department,
  manager_id    integer REFERENCES employee,
  hired_on      date NOT NULL,
  is_active     boolean NOT NULL DEFAULT true,
  deleted_at    timestamptz
);
CREATE TABLE salary (
  employee_id integer NOT NULL REFERENCES employee,
  from_date   date NOT NULL,
  to_date     date,
  amount      numeric(12,2) NOT NULL CHECK (amount > 0),
  PRIMARY KEY (employee_id, from_date)
);
CREATE TABLE project (project_id serial PRIMARY KEY, code varchar(10) NOT NULL UNIQUE, ends_on date);
CREATE TABLE assignment (
  employee_id integer REFERENCES employee ON DELETE CASCADE,
  project_id  integer REFERENCES project ON DELETE CASCADE,
  percent     smallint NOT NULL CHECK (percent BETWEEN 1 AND 100),
  PRIMARY KEY (employee_id, project_id)
);
CREATE TABLE leave_request (
  leave_id    serial PRIMARY KEY,
  employee_id integer NOT NULL REFERENCES employee,
  from_date   date NOT NULL,
  to_date     date NOT NULL CHECK (to_date >= from_date),
  status      varchar(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected'))
);
CREATE VIEW current_salary AS SELECT employee_id, amount FROM salary WHERE to_date IS NULL;

INSERT INTO department (name) VALUES ('Engineering'),('Sales'),('Finance'),('HR'),('Support'),('Legal');
INSERT INTO employee (first_name,last_name,email,department_id,manager_id,hired_on,is_active,deleted_at)
SELECT 'First'||g, 'Last'||(g%90), 'emp'||g||'@example.com', CASE WHEN g%37=0 THEN NULL ELSE 1+g%5 END,
       CASE WHEN g>10 THEN 1+g%10 END, date '2015-01-01'+g*3, g%14<>0,
       CASE WHEN g%14=0 THEN timestamptz '2026-06-01' END
FROM generate_series(1,800) g;
INSERT INTO salary SELECT employee_id, hired_on, hired_on+365, 400000+(employee_id*7919)%900000 FROM employee;
INSERT INTO salary SELECT employee_id, hired_on+366, NULL, 500000+(employee_id*7919)%1200000 FROM employee;
INSERT INTO project (code, ends_on) SELECT 'PRJ-'||g, CASE WHEN g%3=0 THEN date '2026-12-31' END FROM generate_series(1,30) g;
INSERT INTO assignment SELECT e, 1+(e+n)%30, 25*n FROM generate_series(1,800) e, generate_series(1,2) n;
INSERT INTO leave_request (employee_id,from_date,to_date,status)
SELECT 1+g%800, date '2026-01-01'+g%300, date '2026-01-03'+g%300, (ARRAY['pending','approved','rejected'])[1+g%3]
FROM generate_series(1,1500) g;
CREATE INDEX ON employee (department_id);
CREATE INDEX ON employee (manager_id);
CREATE INDEX ON leave_request (employee_id, from_date);
