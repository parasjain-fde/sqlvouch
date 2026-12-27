# Practice databases

Nine made-up databases, so sqlvouch is not built around one shape of data. 01-06 are unusual cases; 07-09 are the kind most companies have.

| Database | Story | What it tests |
|---|---|---|
| sv_night_ward | Hospital emergency ward at night | enum types, CHECK rules, empty values that mean "not yet", a view |
| sv_deep_space | Agency listening to space probes | two schemas, partitioned table, JSONB, arrays, materialized view |
| sv_seed_vault | Village seed lending vault | custom types, generated column, ranges, a table pointing to itself |
| sv_guild_market | Market inside an online game | UUIDs, deferred rules, triggers, functions |
| sv_museum_legacy | Old, messy museum catalogue | Mixed Case names, a column named "order", no primary key, broken references |
| sv_monsoon_freight | Goods trains in the monsoon | two-column keys, intervals, about 50,000 rows in one table (small data; 900,000 at full size) |
| sv_company_hr | Employee records | manager links, soft delete, salary history, many-to-many, a view |
| sv_online_store | Customers, products, orders | everyday joins, order totals, stock rules, index on lower(email) |
| sv_retail_bank | Accounts and transactions | money, a separate audit schema, partial index, long history |

Load the small data: `powershell -ExecutionPolicy Bypass -File testbeds\load_all.ps1`

**Warning:** `load_all.ps1` deletes all nine `sv_` databases and replaces the full-size data with the small data.

## Full-size data (about 950 MB)
From the project folder, with the virtual environment active:

```
pip install -r testbeds\requirements.txt
python testbeds\generate.py
```

It deletes and rebuilds the nine `sv_` databases. `--only online_store` rebuilds one; `--size small` goes back to the small data.

## Live activity
```
python testbeds\live.py
```
Keeps changing the store, bank, freight and hospital databases until you press Ctrl+C. Options: `--rate 20` (changes per second), `--hold-locks` (keeps a change open for 3 seconds now and then).
