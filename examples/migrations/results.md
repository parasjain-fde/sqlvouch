# Results

Written by `run_migrations.py --write`. What it shows, and what it does not: see the [README](README.md).

| Database | Queries | Really broken | Caught | Not sure | Missed | False alarms | Works, but not sure | Works, but another result |
|---|---|---|---|---|---|---|---|---|
| night_ward | 10 | 6 | 5 | 1 | 0 | 0 | 1 | 1 |
| deep_space | 10 | 5 | 4 | 0 | 1 | 0 | 0 | 1 |
| seed_vault | 10 | 5 | 5 | 0 | 0 | 0 | 0 | 1 |
| guild_market | 10 | 5 | 5 | 0 | 0 | 0 | 0 | 0 |
| museum_legacy | 10 | 5 | 5 | 0 | 0 | 0 | 0 | 0 |
| monsoon_freight | 10 | 5 | 5 | 0 | 0 | 0 | 0 | 2 |
| company_hr | 10 | 5 | 5 | 0 | 0 | 0 | 1 | 0 |
| online_store | 10 | 6 | 5 | 0 | 1 | 0 | 0 | 0 |
| retail_bank | 10 | 5 | 5 | 0 | 0 | 0 | 0 | 1 |
| **Total** | 90 | 47 | 44 | 1 | 2 | 0 | 2 | 6 |

## Missed

These queries fail, but sqlvouch passed them.

- `deep_space/app.py:55` store_frame: `NotNullViolation: null value in column "mode" of relation "telemetry_2026" violates not-null constraint`
- `online_store/app.py:69` place_order: `NotNullViolation: null value in column "channel" of relation "orders" violates not-null constraint`

## Silent changes

These queries still work, but give another result. sqlvouch cannot see this.
The table shows the first row that differs.

| Query | Before | After |
|---|---|---|
| `night_ward/app.py:21` waiting_list | `(140, 'Patient 141', 'red')` | `(140, 'Patient 141', 'immediate')` |
| `deep_space/app.py:28` frames_in_mode | `(667,)` | `(0,)` |
| `seed_vault/app.py:48` loans_in_season | `(100,)` | `(0,)` |
| `monsoon_freight/app.py:8` halts | `('ST07', datetime.timedelta(seconds=960))` | `('ST07', 16)` |
| `monsoon_freight/app.py:41` insurance_unknown | `(16740,)` | `(0,)` |
| `retail_bank/app.py:63` branch_accounts | `('Client 10', 90001010)` | `('Client 10', '90001010')` |

## Every result

### night_ward

Wards get their own table, one name column is renamed, and a triage level is renamed. See the [migration](night_ward/migration.sql) and the [queries](night_ward/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 8 | find_patient | UndefinedColumn: column "full_name" does not exist | failed: column "full_name" does not exist | caught |
| 15 | free_beds | UndefinedColumn: column "ward" does not exist | failed: column "ward" does not exist. Did you mean "ward_id"? | caught |
| 21 | waiting_list | works, **another result** | passed | works, passed |
| 28 | red_patients_now | InvalidTextRepresentation: invalid input value for enum triage_level: "red" | failed: invalid input value for enum triage_level: "red" | caught |
| 33 | admissions_by_triage | InvalidTextRepresentation: invalid input value for enum triage_level: "red" | not sure: value 1 is text, and only running the query shows whether it fits triage_level | not sure |
| 40 | admit | works, same result | not sure: value 3 is text, and only running the query shows whether it fits triage_level | works, not sure |
| 47 | discharge | works, same result | passed | works, passed |
| 54 | latest_vitals | works, same result | passed | works, passed |
| 62 | beds_used_per_ward | UndefinedColumn: column b.ward does not exist | failed: column "ward" does not exist. Did you mean "ward_id"? | caught |
| 68 | add_patient | UndefinedColumn: column "full_name" of relation "patient" does not exist | failed: column "full_name" does not exist | caught |

### deep_space

Distances and instruments get their own tables, the mode leaves the JSON, and a dish column is renamed. See the [migration](deep_space/migration.sql) and the [queries](deep_space/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 9 | far_probes | UndefinedColumn: column "distance_km" does not exist | failed: column "distance_km" does not exist | caught |
| 16 | probes_with | UndefinedColumn: column "instruments" does not exist | failed: column "instruments" does not exist | caught |
| 23 | dishes | UndefinedColumn: column "metres" does not exist | failed: column "metres" does not exist | caught |
| 28 | frames_in_mode | works, **another result** | passed | works, passed |
| 35 | latest_signals | works, same result | passed | works, passed |
| 42 | daily_signal | works, same result | passed | works, passed |
| 49 | mean_temperature | works, same result | passed | works, passed |
| 55 | store_frame | NotNullViolation: null value in column "mode" of relation "telemetry_2026" violates not-null constraint | passed | missed |
| 62 | frames_per_dish | works, same result | passed | works, passed |
| 69 | register_probe | UndefinedColumn: column "distance_km" of relation "probe" does not exist | failed: column "distance_km" does not exist | caught |

### seed_vault

The home is split into two columns, weights say their unit, and a season is renamed. See the [migration](seed_vault/migration.sql) and the [queries](seed_vault/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 8 | keepers_in | UndefinedColumn: column "home" does not exist | failed: column "home" does not exist | caught |
| 15 | open_loans | UndefinedColumn: column "lent" does not exist | failed: column "lent" does not exist. Did you mean "lent_on"? | caught |
| 20 | sow_on_day | works, same result | passed | works, passed |
| 27 | descendants | works, same result | passed | works, passed |
| 35 | lend | UndefinedColumn: column "lent" of relation "loan" does not exist | failed: column "lent" does not exist. Did you mean "lent_on"? | caught |
| 42 | give_back | UndefinedColumn: column "returned" of relation "loan" does not exist | failed: column "returned" does not exist. Did you mean "returned_grams"? | caught |
| 48 | loans_in_season | works, **another result** | passed | works, passed |
| 55 | best_varieties | works, same result | passed | works, passed |
| 61 | keeper_by_phone | works, same result | passed | works, passed |
| 69 | add_keeper | UndefinedColumn: column "home" of relation "keeper" does not exist | failed: column "home" does not exist | caught |

### guild_market

Sales move to their own table, the ban flag becomes a status, and two names change. See the [migration](guild_market/migration.sql) and the [queries](guild_market/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 10 | find_player | UndefinedColumn: column "handle" does not exist | failed: column "handle" does not exist | caught |
| 17 | open_listings | UndefinedColumn: column "sold_to" does not exist | failed: column "sold_to" does not exist | caught |
| 24 | richest_guilds | UndefinedFunction: function guild_wealth(integer) does not exist | failed: function "guild_wealth" does not exist | caught |
| 29 | give_gold | works, same result | passed | works, passed |
| 37 | ban | UndefinedColumn: column "banned" of relation "player" does not exist | failed: column "banned" does not exist | caught |
| 43 | offer | works, same result | passed | works, passed |
| 50 | rare_items | works, same result | passed | works, passed |
| 57 | guild_sizes | works, same result | passed | works, passed |
| 64 | buy | UndefinedColumn: column "sold_to" does not exist | failed: column "sold_to" does not exist | caught |
| 70 | new_leader | works, same result | passed | works, passed |

### museum_legacy

The main table gets plain lower-case names, and values become plain numbers. See the [migration](museum_legacy/migration.sql) and the [queries](museum_legacy/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 8 | artefact | UndefinedTable: relation "Artefact" does not exist | failed: table "Artefact" does not exist. Did you mean "artefact"? | caught |
| 15 | on_shelf | UndefinedTable: relation "Artefact" does not exist | failed: table "Artefact" does not exist. Did you mean "artefact"? | caught |
| 21 | open_galleries | works, same result | passed | works, passed |
| 28 | movements | UndefinedColumn: column "ArtefactNo" does not exist | failed: column "ArtefactNo" does not exist. Did you mean "artefact_no"? | caught |
| 35 | log_movement | UndefinedColumn: column "ArtefactNo" of relation "movement_log" does not exist | failed: column "ArtefactNo" does not exist. Did you mean "artefact_no"? | caught |
| 41 | on_loan | works, same result | passed | works, passed |
| 49 | value_per_gallery | UndefinedTable: relation "Artefact" does not exist | failed: table "Artefact" does not exist. Did you mean "artefact"? | caught |
| 54 | movements_per_year | works, same result | passed | works, passed |
| 60 | lend_out | works, same result | passed | works, passed |
| 67 | close_gallery | works, same result | passed | works, passed |

### monsoon_freight

Delays become whole minutes, weights become kilograms, flood risk gets levels, and insurance may not be empty. See the [migration](monsoon_freight/migration.sql) and the [queries](monsoon_freight/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 8 | halts | works, **another result** | passed | works, passed |
| 16 | late_trains | UndefinedFunction: operator does not exist: integer > interval | failed: the types do not fit: operator does not exist: integer > interval | caught |
| 23 | flood_stations | UndefinedColumn: column "flood_prone" does not exist | failed: column "flood_prone" does not exist | caught |
| 29 | tonnes_per_cargo | UndefinedColumn: column "tonnes" does not exist | failed: column "tonnes" does not exist | caught |
| 34 | departures | works, same result | passed | works, passed |
| 41 | insurance_unknown | works, **another result** | passed | works, passed |
| 48 | add_load | UndefinedColumn: column "tonnes" of relation "wagon_load" does not exist | failed: column "tonnes" does not exist | caught |
| 54 | halts_because_of | works, same result | passed | works, passed |
| 62 | report_delay | DatatypeMismatch: column "delay" is of type integer but expression is of type interval | failed: value 1 is timedelta, but the query needs integer | caught |
| 68 | route | works, same result | passed | works, passed |

### company_hr

One name column, no active flag, a clearer salary column, and leave status becomes an enum. See the [migration](company_hr/migration.sql) and the [queries](company_hr/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 8 | by_email | UndefinedColumn: column "first_name" does not exist | failed: column "first_name" does not exist | caught |
| 15 | headcount | UndefinedColumn: column e.is_active does not exist | failed: column "is_active" does not exist | caught |
| 20 | team | works, same result | passed | works, passed |
| 27 | salary_now | works, same result | passed | works, passed |
| 35 | salary_history | UndefinedColumn: column "amount" does not exist | failed: column "amount" does not exist | caught |
| 41 | pending_leave | works, same result | passed | works, passed |
| 47 | ask_leave | works, same result | passed | works, passed |
| 54 | decide_leave | works, same result | not sure: value 1 is text, and only running the query shows whether it fits leave_status | works, not sure |
| 62 | leave_report | UndefinedFunction: function upper(leave_status) does not exist | failed: function upper(leave_status) does not exist | caught |
| 68 | hire | UndefinedColumn: column "first_name" of relation "employee" does not exist | failed: column "first_name" does not exist | caught |

### online_store

Prices in paise, payment methods in a table, phones in a table, a clearer address column, and every order needs a channel. See the [migration](online_store/migration.sql) and the [queries](online_store/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 8 | product | UndefinedColumn: column "price" does not exist | failed: column "price" does not exist | caught |
| 14 | orders_of | works, same result | passed | works, passed |
| 21 | ship | works, same result | passed | works, passed |
| 28 | order_total | works, same result | passed | works, passed |
| 36 | revenue_per_method | UndefinedColumn: column "method" does not exist | failed: column "method" does not exist. Did you mean "method_id"? | caught |
| 42 | default_address | UndefinedColumn: column "pincode" does not exist | failed: column "pincode" does not exist | caught |
| 49 | find_customer | UndefinedColumn: column "phone" does not exist | failed: column "phone" does not exist | caught |
| 55 | low_stock | works, same result | passed | works, passed |
| 63 | pay | UndefinedColumn: column "method" of relation "payments" does not exist | failed: column "method" does not exist. Did you mean "method_id"? | caught |
| 69 | place_order | NotNullViolation: null value in column "channel" of relation "orders" violates not-null constraint | passed | missed |

### retail_bank

Account numbers become text, the identity check gets a date, and the audit table is renamed. See the [migration](retail_bank/migration.sql) and the [queries](retail_bank/app.py).

| Line | Query | Really run after the migration | sqlvouch said | Verdict |
|---|---|---|---|---|
| 10 | balance | UndefinedFunction: operator does not exist: character varying = integer | failed: value 1 is int, but the query needs text | caught |
| 17 | recent_transactions | UndefinedFunction: operator does not exist: character varying = integer | failed: value 1 is int, but the query needs text | caught |
| 23 | post | works, same result | passed | works, passed |
| 31 | clients_to_verify | UndefinedColumn: column "kyc_done" does not exist | failed: column "kyc_done" does not exist | caught |
| 36 | open_savings_per_city | works, same result | passed | works, passed |
| 43 | change_balance | UndefinedFunction: operator does not exist: character varying = integer | failed: value 2 is int, but the query needs text | caught |
| 50 | audit_trail | UndefinedTable: relation "audit.change_log" does not exist | failed: table "audit.change_log" does not exist | caught |
| 56 | monthly_totals | works, same result | passed | works, passed |
| 63 | branch_accounts | works, **another result** | passed | works, passed |
| 70 | by_reference | works, same result | passed | works, passed |
