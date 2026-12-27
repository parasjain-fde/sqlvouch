# Demo: an AI agent checks its own SQL

The other example is [Nine migrations, 90 older queries](migrations/README.md).

A small model on your own computer writes SQL for ten questions about a made-up online shop. sqlvouch checks each query. If it finds a mistake, the model gets the message and may correct its query, at most twice.

**The model's SQL is never run,** so the demo changes no data.

## Run it

You need the [set-up for contributors](../CONTRIBUTING.md#set-up), including the practice databases, and [Ollama](https://ollama.com). The model is a download of about 1 GB:

```
ollama pull qwen2.5-coder:1.5b
```

Say where the practice database is, then start the demo in the project folder:

```
# macOS, Linux
export DATABASE_URL="postgresql://postgres@localhost/sv_online_store"

# Windows PowerShell
$env:DATABASE_URL = "postgresql://postgres@localhost/sv_online_store"

python examples/ask_and_check.py
```

- `--question 3` asks only the third question.
- `--show-prompt` prints what the model is told: table names, column names, column types and foreign keys. It gets no rows.

## What the outcomes mean

| Outcome | Meaning |
|---|---|
| passed first time | sqlvouch found no problem in the first query |
| passed after a correction | The first query had a problem, and a later one passed |
| still failing | The last query still has an error |
| not sure | sqlvouch could not check the last query, or not completely |

**A query that passed may still not answer the question.** sqlvouch checks that a query fits the database. It cannot know what you meant.

## One real run

This is one run on 27 December 2026, on a laptop with 8 GB of memory and no graphics card. It took about a minute. It is an example, not a benchmark, and your run may differ. The questions and the instructions were written before the run and not changed after it.

| Outcome | Questions |
|---|---|
| passed first time | 9 |
| passed after a correction | 1 |
| still failing | 0 |
| not sure | 0 |

The correction, from the [full output](example-run.txt):

```text
=== Question 8: Which 5 products sold the most units?

Try 1:
    SELECT p.name, SUM oi.quantity * oi.unit_price AS total_sales
    FROM products p
    JOIN order_items oi ON p.id = oi.product_id
    GROUP BY p.name
    ORDER BY total_sales DESC
    LIMIT 5
sqlvouch: failed
  - syntax error at or near "."

Try 2:
    SELECT p.name, SUM(oi.quantity * oi.unit_price) AS total_sales
    FROM products p
    JOIN order_items oi ON p.id = oi.product_id
    GROUP BY p.name
    ORDER BY total_sales DESC
    LIMIT 5
sqlvouch: passed
Outcome: passed after a correction (9 seconds)
```

## Did the queries answer the questions?

A person has to judge this. Each final query was read and compared with the data: **4 answer the question, 2 partly, and 4 do not.** All 10 had passed the check.

| Question | Answered? | Why not, or what to know |
|---|---|---|
| 1. Number of customers | Yes |  |
| 2. 10 most expensive products in stock | No | Asks for categories with `parent_id = 0`. There are none, so the result would be empty |
| 3. Products in each category | Partly | Leaves out the 8 of 40 categories that have no products |
| 4. Default addresses in each city | Yes |  |
| 5. Orders in March 2026 | No | Shows the customer, but not which order |
| 6. Money by payment method | Yes |  |
| 7. Customers without an order | Partly | Finds the right customers, but shows only names, and many customers share a name |
| 8. 5 products with the most units sold | No | Adds up money instead of units |
| 9. 10 most valuable delivered orders | Yes | Only because prices never changed in this data: it uses today's price, not the price paid |
| 10. Sales by month and category | No | Uses a status that does not exist, `completed`, so the result would be empty. Also shows the customer as the category |

So the check caught the one query that could not run. It did not catch the queries that run but mean something else, and it does not claim to.
