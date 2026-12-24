# AutoHeal: AI-Based Self-Healing Data Pipeline
## Phase 2: AI Diagnosis and Self-Healing (Implementation Report)

---

## 1. Goal

Phase 1 built a pipeline that *detects* data problems. Phase 2 makes it *heal itself*: for every problem it diagnoses the likely cause, chooses a repair, scores how confident it is in that repair, applies only confident repairs, sends uncertain ones to a human, verifies the result, and records everything for evaluation and learning.

Status: **complete and tested (44 tests passing, plus 1 optional Spark test).**

---

## 2. What maps to the presentation's diagnosis table

| Problem | AI diagnosis | Recovery in AutoHeal |
|---|---|---|
| Missing value | MCAR/MAR test (chi-square: does missingness depend on another column?) | **ML imputation with model selection**: global, group-wise, catalogue and Random Forest imputers are scored on known values; the best one fills the gaps and its measured accuracy is the confidence |
| Duplicate | Exact match, and **high-similarity** near-duplicates (same order re-submitted seconds later under a new ID) | Remove; confidence falls as the time gap grows |
| Wrong format | Schema violation, with the specific cause (date format, currency symbol, unit suffix, ...) | Transform to the standard format; ambiguous dates (05/10 = 5 Oct or 10 May?) resolved using the batch date as evidence |
| Extreme outlier | Contextual anomaly: price compared with the product's catalogue price | Price ~100x catalogue = decimal-shift error, **corrected**; impossible quantity, **held for review** (true value unknowable); no known cause, **quarantined** |
| Schema drift | Missing / new / renamed columns | **Adaptive schema mapping** by name similarity (40%) + value similarity (60%: format fit, distribution KS test, category overlap) |
| Data drift | PSI and KS test against the last 7 days in the warehouse | Flag and alert; data kept as received (a real change is not an error) |
| Batch anomaly | Isolation Forest + z-score check on 8 batch features, trained on 180 normal days profiled with **PySpark** | Flag and alert, with the unusual features named |
| Low confidence | Confidence below 0.8 | **Human approval** through the review queue (`review.py`) |

---

## 3. How a batch is healed

```mermaid
flowchart TD
    A[Raw batch] --> B[Schema check and adaptive mapping]
    B -- mapping uncertain --> R1[Review queue: batch paused]
    B --> C[Remove exact duplicates]
    C --> D[Fix formats]
    D --> E[Remove near-duplicates]
    E --> F[Correct / hold / quarantine outliers]
    F --> G[Diagnose and impute missing values]
    G --> H{Confidence >= 0.8?}
    H -- yes --> I[Apply repair]
    H -- no --> R2[Row held for review]
    I --> J[Verify: re-run all checks]
    J -- fails --> K[Roll back to original values and quarantine]
    J -- passes --> L[Clean batch continues to the warehouse]
    L --> M[Batch anomaly and drift checks]
    I & K & R2 & M --> N[(Repair log, incidents, quality scores)]
```

### Confidence policy
- **Applied automatically** if confidence >= 0.8 (configurable in `config/pipeline.yaml`).
- **Held for review** if below. The row is kept out of the warehouse until a reviewer approves or rejects it.
- **Quarantined** if no safe repair exists (missing order or product ID, outlier with no known cause, rejected by reviewer, failed verification).
- **Never guessed:** a missing customer ID or a payment method that cannot be predicted is marked `unknown`, not invented.

### Verification and rollback
After repair, every check is run again on the batch. Any row that still fails is restored to its original values and quarantined, and its repairs are marked `rolled_back`. A second check rejects imputed numbers that do not look like real values (mean more than 3 standard deviations from known values). A test feeds in a deliberately broken imputer and confirms all its repairs are rolled back.

### Learning from the reviewer
When a reviewer approves a column mapping (e.g. `client_ref -> customer_id`), it is stored as a learned alias. The next batch with the same rename is mapped automatically with no review. This is demonstrated in the experiment (day 6).

---

## 4. Where PySpark is used

`prepare_data/build_baseline.py --engine spark` profiles every historical batch in one distributed Spark job and computes 8 data-quality features per batch (row count, null rate, duplicate rate, invalid-format rate, mean price, mean quantity, distinct-customer ratio, completion rate). These train the batch anomaly detector.
- The Spark and pandas versions give identical results (verified by a test).
- On Windows, Spark cannot read files without Hadoop's `winutils.exe`. Files are read with pandas and handed to Spark, and all computation runs in Spark. On Linux or a cluster, `spark.read.csv` is used directly.

---

## 5. Experiment results

`python experiments/run_experiment.py` builds 180 normal days, trains the detector, then runs 6 fault scenarios through AutoHeal and through a **conventional rule-based cleaner** (drop duplicates, mean/mode fill, IQR clipping, no schema adaptation). Both outputs are scored cell by cell against the known clean data.

| Day | Scenario | Quality before → after | AutoHeal wrong cells | Baseline wrong cells | AutoHeal held for review | Detected as |
|---|---|---|---|---|---|---|
| 10-01 | Mixed faults (missing, duplicates, near-duplicates, formats, outliers) | 81.3% → 100% | **0** (7 marked unknown) | 113 (+8 duplicate orders kept) | 18 rows | anomaly |
| 10-02 | 3 columns renamed + new column | 99.2% → 100% | **0** | **batch failed** | 2 mappings (approved) | schema drift |
| 10-03 | Decimal-shifted prices, impossible quantities | 95.0% → 100% | **0** | 99 | 14 rows | anomaly |
| 10-04 | All prices +35% (real change) | unchanged, kept | **0** | 106 (clipped real prices) | 0 | data drift + anomaly |
| 10-05 | 60% of orders missing | n/a | **0** | 39 | 0 | anomaly (row count z = -4.3) |
| 10-06 | Mixed faults + same renames | 81.4% → 100% | **0** (7 unknown) | **batch failed** | 17 rows | learned mapping, anomaly |

- **Accuracy:** AutoHeal wrote **no incorrect values** in any scenario. The rule-based baseline wrote 39–113 incorrect values per day and could not process renamed columns at all.
- **Cost of caution:** AutoHeal holds about 3% of rows for human review when it cannot be sure (e.g. a missing quantity, which is random per order and cannot be predicted).
- **False alarms:** none of 200 new normal days triggered an anomaly in the detector benchmark.

### Limitations (stated honestly)
- **The detector needed more than extra data.** With 30 training days the Isolation Forest caught few faults alone. Adding days without other changes made it worse. Training on 180 days, comparing order counts with the same kind of day (weekday or weekend) and using a 1% cut-off raised its solo detection on 50 test days per fault to 100% mixed faults, 98% outliers, 90% lost orders and 28% price rises, with 0 false alarms on 200 new normal days. Price rises are still mainly caught by the z-score check and drift tests.
- **Synthetic data.** The data and faults are generated, which is what makes cell-level ground truth possible. Results on real data will differ.
- **Simulated reviewer.** In the experiment only schema mappings are approved, by a simulated reviewer, to demonstrate learning. Row-level reviews are left pending.

---

## 6. Data for the Power BI dashboard

`python reports/export_powerbi.py` (also run at the end of the experiment) writes these tables to `data/powerbi/`. See `docs/guides/PowerBI_Dashboard_Guide.md`.

| File | Contents |
|---|---|
| quality_scores.csv | Quality before/after, rows in/out/quarantined/pending per batch |
| incidents.csv | One row per issue type and column per batch, with diagnosis |
| repair_log.csv | Every repair: old value, new value, confidence, decision |
| review_queue.csv | Items waiting for or decided by a human |
| batch_monitoring.csv | Batch features, anomaly score, threshold, flag (history and runs) |
| drift_checks.csv | PSI / KS results per column per batch |
| method_comparison.csv | AutoHeal vs baseline per scenario |
| pipeline_runs.csv | Every pipeline run and its status |
| fact_orders.csv, daily_sales_summary.csv, quarantine_orders.csv | Warehouse tables |

---

## 7. How to run

```bash
pip install -r requirements.txt

# Full Phase 2 demo (about 1 minute; resets generated data)
python experiments/run_experiment.py                  # uses PySpark (needs Java 17+)
python experiments/run_experiment.py --engine pandas  # without Spark

# Day-to-day use
python prepare_data/build_baseline.py --start 2026-09-01 --end 2026-09-30 --engine spark
python run_pipeline.py --date 2026-10-01
python review.py list
python review.py approve 12 13            # or: approve --all --date 2026-10-01
python run_pipeline.py --date 2026-10-01  # re-run applies the decisions
python reports/export_powerbi.py

python -m pytest -q                       # 44 tests
set RUN_SPARK_TESTS=1 && python -m pytest -q -k spark   # optional Spark parity test
```

---

## 8. Files added in Phase 2

| File | Purpose |
|---|---|
| `pipeline/healing/engine.py` | Runs detect, diagnose, repair, verify for one batch |
| `pipeline/healing/detection.py` | Near-duplicates, schema differences, batch anomaly model, drift checks |
| `pipeline/healing/diagnosis.py` | Likely cause of each issue (MCAR/MAR test, decimal shift, ...) |
| `pipeline/healing/imputation.py` | ML imputation with measured confidence |
| `pipeline/healing/recovery.py` | Adaptive schema mapping, format and date repair |
| `pipeline/healing/store.py` | Repair log, incidents, review queue, learned aliases |
| `pipeline/healing/features.py`, `spark_features.py` | Batch features in pandas and PySpark |
| `pipeline/baseline.py` | Conventional rule-based cleaner (comparison baseline) |
| `pipeline/evaluation.py` | Cell-level scoring against ground truth |
| `pipeline/faults.py` | Fault scenarios (extended) |
| `prepare_data/build_baseline.py`, `review.py`, `experiments/run_experiment.py`, `reports/export_powerbi.py` | Command-line tools |
| `tests/test_healing.py` | 14 Phase 2 tests + 1 optional Spark test |

---

## 9. Next: Phase 3 (from the presentation)
- Build the Power BI dashboard from the exported tables.
- Larger evaluation: more days, more scenarios, repeated runs with different seeds, processing-time measurements.
- Integrate and test all modules end to end; final report and demonstration.
