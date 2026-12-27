-- Account numbers become text, the identity check gets a date, and the audit table is renamed.
ALTER TABLE txn DROP CONSTRAINT txn_account_no_fkey;
ALTER TABLE account ALTER COLUMN account_no TYPE varchar(20) USING account_no::text;
ALTER TABLE txn ALTER COLUMN account_no TYPE varchar(20) USING account_no::text;
ALTER TABLE txn ADD CONSTRAINT txn_account_no_fkey FOREIGN KEY (account_no) REFERENCES account;
ALTER TABLE client ADD COLUMN kyc_verified_at timestamptz;
UPDATE client SET kyc_verified_at = timestamptz '2026-01-01' WHERE kyc_done;
ALTER TABLE client DROP COLUMN kyc_done;
ALTER TABLE audit.change_log RENAME TO event;
