# AI-Based Self-Healing Data Pipeline
## Phase 1: Base ETL Pipeline (Implementation Report)

---

## 1. Goal of Phase 1

Build the **foundation pipeline** that the AI self-healing engine will monitor and repair in later phases. A self-healing system needs three things from its pipeline:

1. **A working ETL flow:** ingest → validate/clean → transform → load.
2. **Structured orchestration:** tasks with dependencies, retries and clear failure states.
3. **Rich telemetry:** every run must record what happened (status, timings, row counts, schema, data statistics) so the AI has data to learn "normal" behaviour from.

Phase 1 delivers all three. Status: **complete and tested (20/20 tests passing).**

---

## 2. What was built

| Component | File | What it does |
|---|---|---|
| Configuration | `config/pipeline.yaml`, `pipeline/config.py` | Paths, API settings, retry policy, generator settings |
| Data generator | `pipeline/datagen.py`, `prepare_data/generate_data.py` | Creates realistic synthetic e-commerce data (product DB + one orders CSV per day) |
| Ingestion | `pipeline/ingestion.py` | Extracts from **3 source types**: CSV file, SQLite DB, REST API |
| Cleaning & validation | `pipeline/transformation.py` | Schema check, type coercion, dedup, text normalisation, rejects invalid rows with a reason |
| Transformation | `pipeline/transformation.py` | Joins product data, currency conversion (→ USD & INR), revenue/cost/profit, daily summary |
| Loading | `pipeline/loading.py` | Writes fact, summary and quarantine tables; **idempotent** per batch date |
| Orchestrator | `pipeline/orchestrator.py` | DAG runner: dependency ordering, cycle detection, retries with exponential backoff, upstream-failure propagation |
| Metadata store | `pipeline/metadata.py` | Records runs, task attempts, schema snapshots and column profiles |
| Error types | `pipeline/exceptions.py` | Retryable vs non-retryable errors (first signal for later diagnosis) |
| DAG definition | `pipeline/dag.py` | Wires all tasks into the pipeline |
| CLI | `run_pipeline.py` | Run one day or backfill a date range |
| Tests | `tests/` | 20 unit + integration tests |

---

## 3. Pipeline DAG

```mermaid
flowchart LR
    A[extract_orders<br/>CSV] --> D[profile_raw_data]
    B[extract_products<br/>SQLite] --> D
    A --> E[clean_orders]
    D --> E
    E --> F[transform_orders]
    B --> F
    C[extract_exchange_rates<br/>REST API] --> F
    F --> G[build_daily_summary]
    F --> H[load_warehouse]
    G --> H
    E --> H
    H --> W[(warehouse.db)]
    D -.-> M[(metadata.db)]
    H -.-> M
```

| Task | Input | Output | Retries |
|---|---|---|---|
| extract_orders | `data/raw/orders/orders_<date>.csv` | Raw orders DataFrame | 3 (backoff 1s, 2s, 4s) |
| extract_products | `data/raw/source_products.db` | Product catalogue | 3 |
| extract_exchange_rates | Frankfurter API (`api.frankfurter.dev`) | USD→INR/EUR/GBP rates | Fallback: cache → defaults |
| profile_raw_data | Raw orders + products | Schema snapshot + column profile in metadata | – |
| clean_orders | Raw orders | Clean orders + rejected rows | – (non-retryable on schema error) |
| transform_orders | Clean orders + products + rates | Enriched fact rows | – |
| build_daily_summary | Enriched orders | Revenue/profit by date × category × country | – |
| load_warehouse | All of the above | 3 warehouse tables | – |

---

## 4. Data sources (synthetic but realistic)

- **Product catalogue (SQLite):** 50 products across 5 categories (Electronics, Books, Clothing, Home & Kitchen, Sports) with list and cost prices.
- **Daily orders (CSV):** about 500 orders/day (Poisson-distributed, +30% on weekends), customers from 5 countries paying in local currency (INR, USD, GBP, EUR), 5 payment methods, and 3 order statuses.
- **Realistic dirt in normal data:** about 0.5% missing payment methods and about 0.2% duplicate rows, so cleaning has real work.
- **Live exchange rates:** fetched from the Frankfurter public API for each batch date (e.g. 2026-09-01: 1 USD = 94.95 INR).
- Generation is **reproducible** (fixed seed per day).

---

## 5. Cleaning & validation rules

| Check | Action |
|---|---|
| Required columns missing | Raise `SchemaValidationError` (non-retryable; records missing and unexpected columns, which feeds schema-drift healing in Phase 5) |
| Exact duplicate rows | Removed and counted |
| Same `order_id` with different content | Later row quarantined: `duplicate_order_id` |
| Missing key field (id, product, qty, price, timestamp, currency) | Quarantined: `missing_key_field` |
| Quantity ≤ 0 or not a whole number | Quarantined: `invalid_quantity` |
| Price ≤ 0 | Quarantined: `invalid_price` |
| Product not in catalogue | Quarantined: `unknown_product` |
| Currency without exchange rate | Quarantined: `unsupported_currency` |
| Text fields | Trimmed; currency upper-case; status/payment lower-case; missing payment → `unknown` |

Bad rows are **never silently dropped**. They go to the `quarantine_orders` table with the reason and stage, so they can be inspected or repaired.

---

## 6. Output data model

### Warehouse (`data/warehouse/warehouse.db`)
| Table | Grain | Key columns |
|---|---|---|
| `fact_orders` | One row per valid order | batch_date, order_id, product/category, quantity, unit_price, currency, unit_price_usd, revenue_usd, revenue_inr, cost_usd, profit_usd, order_date, order_hour, country, payment_method, status, fx_rate_source |
| `daily_sales_summary` | date × category × country (completed orders) | orders, units, revenue_usd, profit_usd |
| `quarantine_orders` | One row per rejected record | batch_date, rejected_stage, reject_reason + original fields |

### Metadata store (`data/metadata/metadata.db`): input for the AI in Phase 3
| Table | Contents | Used later for |
|---|---|---|
| `pipeline_runs` | run_id, batch_date, status, start/end, duration, error | Failure history, MTTR |
| `task_runs` | Every task attempt: status, attempt #, duration, rows_in/out, stats JSON, error | Volume anomalies, retry patterns, error classification |
| `schema_snapshots` | Schema (column → dtype) + hash per source per run | Schema-drift detection |
| `data_profiles` | Per column: null rate, distinct count, mean, std, min, max | Null-spike, outlier and distribution-drift detection |

---

## 7. Reliability features already in place
- **Idempotent loads:** each table is partitioned by `batch_date`, and a rerun replaces that day instead of duplicating it (verified: rerunning a day leaves row count unchanged).
- **Retries with exponential backoff** for transient source failures.
- **Retryable vs non-retryable errors:** schema problems are not pointlessly retried.
- **Upstream-failure propagation:** if a task fails, its downstream tasks are marked `upstream_failed`; independent tasks still run.
- **API fallback:** exchange rates come from API → cache → configured defaults, and the source used is recorded (`fx_rate_source`) so stale data can be detected later.
- **Full audit trail:** every attempt is logged in `logs/pipeline.log` and in the metadata DB.

---

## 8. How to run

```bash
# 1. Setup (once)
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt

# 2. Generate 30 days of source data
python prepare_data/generate_data.py --start 2026-09-01 --days 30

# 3. Run the pipeline for one day, or backfill a range
python run_pipeline.py --date 2026-09-01
python run_pipeline.py --start 2026-09-01 --end 2026-09-30

# 4. Run tests
python -m pytest -q
```

### Sample output (successful run)
```
=== Run 2026-09-01_d5336790 started (pipeline=ecommerce_sales_daily, batch_date=2026-09-01) ===
[extract_orders] success in 0.02s {'rows_out': 485, 'source_file': 'orders_2026-09-01.csv'}
[extract_products] success in 0.00s {'rows_out': 50}
[extract_exchange_rates] success in 0.31s {'rows_out': 4, 'rate_source': 'api'}
[profile_raw_data] success in 0.01s {'orders_schema_hash': '40f3abe6c7753600', ...}
[clean_orders] success in 0.01s {'rows_in': 485, 'exact_duplicates_removed': 1, 'rows_rejected': 0, 'rows_out': 484}
[transform_orders] success in 0.01s {'rows_in': 484, 'rows_out': 484, 'rows_rejected': 0}
[build_daily_summary] success in 0.00s {'rows_in': 484, 'rows_out': 25}
[load_warehouse] success in 0.02s {'fact_orders_rows': 484, 'daily_sales_summary_rows': 25, 'quarantine_orders_rows': 0}
=== Run 2026-09-01_d5336790 finished: SUCCESS in 0.41s ===
```

### Sample output (source missing: retries, then a clean failure)
```
[extract_orders] attempt 1 failed (SourceUnavailableError: Orders file not found: orders_2026-10-15.csv); retrying in 1.0s
[extract_orders] attempt 2 failed (...); retrying in 2.0s
[extract_orders] attempt 3 failed (...); retrying in 4.0s
[extract_orders] FAILED after 4 attempt(s): SourceUnavailableError: Orders file not found: orders_2026-10-15.csv
[profile_raw_data] skipped: upstream task failed
...
=== Run 2026-10-15_33aca2fb finished: FAILED in 7.61s ===
```
This failure is exactly what the self-healing engine will handle in later phases.

### Results of a 30-day backfill
- 30 successful runs, **16,426 orders** loaded, with no duplicates after reruns.
- 1,085 column-profile records and 90+ schema snapshots captured in the metadata store.
- Revenue by category (USD, completed orders): Electronics ≈ 3.19M, Home & Kitchen ≈ 1.04M, Sports ≈ 575K, Clothing ≈ 394K, Books ≈ 199K.

---

## 9. Testing

| Test file | Tests | Covers |
|---|---|---|
| `test_transformation.py` | 9 | Dedup, every reject rule, text normalisation, schema error details, currency conversion & profit maths, summary |
| `test_orchestrator.py` | 7 | Dependency order, cycle and unknown-dependency detection, retry then success, no retry on schema error, upstream_failed propagation, metadata logging |
| `test_end_to_end.py` | 4 | Full pipeline run, idempotent reruns, cached-rate fallback, missing-source failure |

**Result: 20 passed.**

---

## 10. How Phase 1 enables the next phases

| Next phase | What it will use from Phase 1 |
|---|---|
| Phase 2: Fault injection | Data generator + orders CSVs (inject renamed columns, nulls, duplicates, outliers, missing files) |
| Phase 3: Detection | `data_profiles`, `schema_snapshots`, `task_runs` as baselines for rules, statistics and Isolation Forest |
| Phase 4: Diagnosis | Error types (`SourceUnavailableError`, `SchemaValidationError`), error messages, reject reasons |
| Phase 5: Remediation | Orchestrator hooks around task failures; quarantine table; idempotent reloads make rerunning safe |

---

## 11. Project structure

```
final year project/
├── config/pipeline.yaml        # configuration
├── pipeline/                   # source code
│   ├── config.py  db.py  exceptions.py  logging_utils.py
│   ├── datagen.py              # synthetic data generator
│   ├── ingestion.py            # extract tasks
│   ├── transformation.py       # clean + transform tasks
│   ├── loading.py              # load task
│   ├── metadata.py             # metadata store
│   ├── orchestrator.py         # DAG runner
│   └── dag.py                  # pipeline definition
├── tests/                      # pytest suite
├── docs/                       # Phase 0 & Phase 1 documents
├── prepare_data/generate_data.py  # CLI: create source data
├── run_pipeline.py             # CLI: run pipeline
├── requirements.txt
└── data/, logs/                # generated at runtime (git-ignored)
```
