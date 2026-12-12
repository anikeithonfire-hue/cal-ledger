# CalLedger

At 50% input a linear 4–20 mA transmitter should give 12 mA. In the [sample file](sweep.csv) it gives 12.03 mA on the way up and 12.02 mA on the way down. If I just save the average, I've already lost one of the things I wanted to check.

So I kept the individual readings in SQLite and let SQL calculate the errors, hysteresis and change in bias from the previous check. Try deleting one line from the CSV before importing it. The database rolls back the whole run.

You need Python 3.12 with SQLite 3.40 or newer. There are no extra packages to install.

## Try it

```sh
python ledger.py
python -m unittest -v
python ledger.py --db bench.db --init --seed
python ledger.py --db bench.db --import-csv sweep.csv --run BENCH-7 TT-607 2026-05-31 REF-19 0.05
python ledger.py --db bench.db --as-of 2026-07-01
```

The first command uses an in-memory demonstration. Run the initialization command once per new database. The five fields after `--run` are run ID, tag, ISO date, reference ID and absolute uncertainty in percent of span. Use [sweep.csv](sweep.csv) for the input format. Every row must have exactly three fields. If a row has an extra column, a missing value or a non-finite current, the import reports the line and rolls back the whole sweep. The demonstration date is fixed at 2026-06-01 unless changed. The date controls due status for the latest records and does not rewind the database.

## What the seed data reveals

| Tag | Peak error (% span) | Queue status | Reason |
|---|---:|---|---|
| LT-204 | 0.62 | FAIL | Even subtracting 0.05 leaves the result above 0.50 |
| TT-302 | 0.48 | REVIEW | The uncertainty interval crosses 0.50 |
| TT-607 | — | NO HISTORY | Registered without a completed run |
| FT-410 | 0.17 | OVERDUE | Passing result, next check due 2026-03-30 |
| PT-506 | 0.14 | DUE SOON | Due within 30 days |
| PT-101 | 0.20 | CURRENT | Mean signed bias increased 0.14 percentage points |

## Database design

```mermaid
erDiagram
    INSTRUMENT ||--o{ CALIBRATION : has
    CALIBRATION ||--|{ READING : seals
    INSTRUMENT {
        text tag PK
        real tolerance_pct
        integer interval_days
    }
    CALIBRATION {
        text run_id PK
        text tag FK
        text checked_on
        text reference_id
        real uncertainty_pct
    }
    READING {
        text run_id PK,FK
        text direction PK
        integer point_pct PK
        real measured_ma
    }
```

[The schema](schema.sql) uses strict tables, a deferred foreign key and a composite primary key. The importer stages readings first. The parent insert requires exactly ten distinct valid points, then seals the run. A failed sweep rolls back. Enable `PRAGMA foreign_keys=ON` on every connection. The CLI does this automatically.

- **point_error** maps each test percentage to engineering units and calculates signed error as 100 × (measured mA − expected mA) / 16. Expected current is 4 + 0.16 × test percentage.
- **run_result** reports the worst absolute error and maximum up/down separation at matching inputs. Hysteresis is descriptive. The example verdict compares peak error plus or minus uncertainty with a per-tag tolerance.
- **trend** uses LAG and ROW_NUMBER to compare signed mean bias chronologically, even for out-of-order inserts.
- **latest** retains instruments with no runs using a left join. [The queue](queue.sql) prioritizes failed and ambiguous results ahead of overdue dates.

```sql
SELECT tag, checked_on, bias_pct, bias_change_pct, hysteresis_pct
FROM trend
WHERE tag = 'PT-101'
ORDER BY checked_on;
```

## Scope

All records are fictional. The decision rule is illustrative. One run per tag per day is supported. A changed range requires a new tag revision. Triggers constrain ordinary writes, while a database owner can alter the schema. A production register would need access controls, signed corrections, reference traceability and a validated uncertainty policy.
