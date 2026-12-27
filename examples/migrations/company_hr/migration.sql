-- One name column, no active flag, a clearer salary column, and leave status becomes an enum.
ALTER TABLE employee ADD COLUMN full_name text;
UPDATE employee SET full_name = first_name || ' ' || last_name;
ALTER TABLE employee ALTER COLUMN full_name SET NOT NULL, DROP COLUMN first_name, DROP COLUMN last_name, DROP COLUMN is_active;
ALTER TABLE salary RENAME COLUMN amount TO annual_amount;
CREATE TYPE leave_status AS ENUM ('pending','approved','rejected');
ALTER TABLE leave_request DROP CONSTRAINT leave_request_status_check;
ALTER TABLE leave_request ALTER COLUMN status DROP DEFAULT;
ALTER TABLE leave_request ALTER COLUMN status TYPE leave_status USING status::leave_status;
ALTER TABLE leave_request ALTER COLUMN status SET DEFAULT 'pending';
