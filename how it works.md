# How sqlvouch works

**sqlvouch checks your SQL before your code runs.** It catches problems early and tells you what it could not check.

```mermaid
flowchart TD
    A([You write SQL]) --> B["<b>1. Check</b> (0.1)<br/>Is it written correctly?<br/><i>Nothing is run</i>"]
    B -- Problem --> F["Read the report and fix it"]
    F --> B
    B -- Passes --> C{"What kind of SQL?"}

    C -- "Query inside your code" --> T["<b>2. Test generation</b> (0.5)<br/>Does it do what you meant?<br/><i>Runs on a test database, then undone</i>"]
    T -- "Not what you meant" --> F
    T -- "You confirm" --> P["Add the check to your pipeline,<br/>so later mistakes are caught"]
    P --> Z([Release your code])

    C -- "One-time change to the database" --> R["<b>2. Rehearse</b> (0.4)<br/>Try it on a test database or a copy<br/><i>Run, then undone</i>"]
    R -- "Fails or looks wrong" --> F
    R -- "Looks right" --> Q["<b>3. Preflight</b> (0.2 and 0.3)<br/>Will it clash with real data?<br/><i>Production, read only</i>"]
    Q -- "Will fail or risky" --> F
    Q -- "No problem found" --> K["Take a backup<br/>Get the expected row count<br/>from a fresh production copy"]
    K --> G["<b>4. Guarded apply</b> (0.4)<br/>Make the real change"]
    G -- "No error and count matches" --> S([Saved])
    G -- "Error or count differs" --> X([Not saved])
    G -- "Connection lost while saving" --> U([Outcome unknown:<br/>check the database])
```

## What you get at each step

| Step | Version | What you get | Example |
|---|---|---|---|
| Check | 0.1 | Mistakes found before the code runs | `column "totl" does not exist` |
| Preflight | 0.2, 0.3 | A warning before real data causes a failure | `12 users have no email` |
| Rehearse | 0.4 | A trial run, with the number of rows affected | `48 rows would change` |
| Guarded apply | 0.4 | A surprising change is not saved | `Expected 48 rows, got 61` |
| Test generation | 0.5 | Questions that expose wrong results | `Should cancelled orders count?` |

## What it cannot promise
- A passing check does not mean the query is safe or does what you meant.
- Emails or outside calls made by database functions cannot be undone.
- A matching row count does not prove the right rows changed.
- Without access to real data, problems caused by that data are not found.

## Where things stand
The version numbers show the plan. Version 0.1 is built and tested, but not released yet. The later versions are not built. PostgreSQL comes first; other databases start at 0.7. For data changes, guarded apply compares row counts. Structure changes have none to compare.
