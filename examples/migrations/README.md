# Nine migrations, 90 older queries

A migration changes the tables of a database. The code that uses them may still expect the old ones. This example shows which older queries break, and what sqlvouch says about each.

**This is not a measurement of real projects.** The queries and migrations were written for this example, for made-up databases, knowing what sqlvouch can check. Your own code may give very different numbers.

## Results

| Outcome | Queries |
|---|---|
| Really broken by the migration | 47 of 90 |
| Broken and caught | 44 |
| Broken, and reported as "not sure" | 1 |
| Broken and missed | 2 |
| Working, but reported as an error | 0 |
| Working, but reported as "not sure" | 2 |
| Working, but with another result | 6 |

- **Missed:** the migration added a column that must be filled, and the older `INSERT` does not fill it.
- **Another result:** sqlvouch passes these, because the query is still valid. Two of them now count 0 rows instead of hundreds.

[results.md](results.md) lists all 90, with every miss and every silent change.

## What is here

- One folder for each database, with its `migration.sql` and the older queries in `app.py`. The tables come from [testbeds](../../testbeds/README.md).
- [run_migrations.py](run_migrations.py) does everything again.

For each database, the script:

1. makes a small copy, called `vouchtmp_...`;
2. really runs all queries, to see that they work. Each one is undone;
3. runs the migration on the copy;
4. really runs all queries again;
5. runs `sqlvouch check`, and compares it with what really happened;
6. deletes the copy.

The queries were finished, and had really been run, before sqlvouch saw them. They were not changed after that.

## Run it again

You need the [set-up for contributors](../../CONTRIBUTING.md#set-up), but not the practice databases. In the project folder:

```
python examples/migrations/run_migrations.py
```

It takes about half a minute. It logs in to PostgreSQL on your own computer as `postgres`, and creates and deletes only databases whose names start with `vouchtmp_`.

- `--write` also saves the results in `results.md`.
- `--keep` leaves the copies, so that you can look at them. `--drop` deletes them.
