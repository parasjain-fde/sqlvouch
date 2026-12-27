# Practice data plan

**Status:** agreed sizes and live activity. Not built yet. Build starts after PostgreSQL 16 is installed and `testbeds\load_all.ps1` shows nine `OK` lines.

## Goal
Nine databases that behave like live systems, about 1 GB together, for testing sqlvouch.

## Rules
- Invented data only. No real people, no employer data.
- Runs only on `localhost`, only on databases whose names start with `sv_`.
- GitHub holds the scripts, never the generated data.

## Target rows

| Database | Size (estimate) | Rows |
|---|---|---|
| sv_online_store | 295 MB | customers 150,000; addresses 200,000; categories 40; products 5,000; orders 500,000; order_items 1,250,000; payments 400,000 |
| sv_retail_bank | 250 MB | branch 200; client 100,000; account 130,000; txn 1,000,000; audit.change_log 100,000 |
| sv_monsoon_freight | 145 MB | station 150; service 60,000; halt 360,000; wagon_load 900,000 |
| sv_company_hr | 80 MB | department 25; employee 30,000; salary 120,000; project 500; assignment 90,000; leave_request 400,000 |
| sv_deep_space | 75 MB | probe 12; dish 8; telemetry 300,000; daily_signal about 8,000 |
| sv_night_ward | 60 MB | patient 40,000; bed 120; admission 70,000; vital_reading 500,000 |
| sv_guild_market | 40 MB | player 30,000; guild 150; item 2,000; listing 250,000 |
| sv_museum_legacy | 25 MB | Gallery 40; Artefact 40,000; movement_log 200,000; loan_out 3,000 |
| sv_seed_vault | 15 MB | variety 600; keeper 8,000; loan 120,000 |

## How it will be built
- One Python script, `testbeds\generate.py`, using psycopg's bulk copy.
- The existing `.sql` files stay as they are for table structure and the small data.
- `--size small`: the current data, for quick automatic tests.
- `--size full`: the rows above, for your laptop.
- A fixed random seed, so every run gives the same data.
- Dates end on the day of the seed setting, not on a moving "today".

## Making it realistic
- A few customers, accounts and players produce much of the activity.
- Festival peaks in the store, salary credits at month start in the bank, monsoon delays in freight, busy nights in the hospital.
- Some empty values and messy entries, most of all in the museum.
- Totals agree: payments match order items, bank balances match transactions, child dates never come before parent dates.

## Live activity script
`testbeds\live.py`, stopped with Ctrl+C:
- Store: new orders with items and payments, status changes.
- Bank: new transactions that update balances and write the audit log.
- Freight: new halts and delay updates.
- Hospital: new admissions, vital readings and discharges.
- Speed is adjustable (default about 5 changes a second).
- Optional `--hold-locks`: keeps a change open for a few seconds now and then, to test how a risky change behaves on a busy table.

## Order of work
1. Add a 2027 partition to space telemetry. The current ones end on 31 December 2026.
2. Build the generator for the online store and check it.
3. Add the other eight databases.
4. Build the live activity script.
5. Measure sizes and adjust row counts.

## Done when
- No table is empty.
- Row counts match this plan and total size is within 15% of 1 GB.
- The consistency checks pass.
- The live script runs for 10 minutes without errors.

Keep about 3 GB of disk free.
