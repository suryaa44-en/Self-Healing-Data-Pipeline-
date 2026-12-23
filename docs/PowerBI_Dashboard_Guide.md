# AutoHeal: Power BI Dashboard Guide

This guide builds the AutoHeal dashboard in **Power BI Desktop** (free, Windows) from the CSV tables the pipeline exports. Budget about an hour the first time.

---

## 1. Produce the data

```bash
python run_experiment.py      # or run the pipeline yourself, then:
python export_powerbi.py
```
All tables are written to `data/powerbi/`. After any new pipeline run, re-run `export_powerbi.py` and press **Refresh** in Power BI.

---

## 2. Load the tables

1. **Home → Get data → Text/CSV**, choose a file in `data/powerbi/`, click **Load**. Repeat for:
   `quality_scores`, `incidents`, `repair_log`, `review_queue`, `batch_monitoring`, `drift_checks`, `method_comparison`, `pipeline_runs`, `fact_orders`, `quarantine_orders`.
2. In **Transform data** (Power Query), check these types and click **Close & Apply**:
   - every `batch_date` column → **Date**
   - `confidence`, `score_before`, `score_after`, `psi`, `anomaly_score`, `threshold`, all `*_pct` columns → **Decimal number**
   - `is_anomaly`, `drifted`, `batch_anomaly` → **Whole number** (or True/False)

## 3. Date table and relationships

**Modeling → New table**:
```DAX
Dates = CALENDAR ( DATE ( 2026, 9, 1 ), DATE ( 2026, 12, 31 ) )
```
In **Model view**, drag `Dates[Date]` onto `batch_date` in: `quality_scores`, `incidents`, `repair_log`, `review_queue`, `batch_monitoring`, `drift_checks`, `pipeline_runs`, `fact_orders`, `quarantine_orders` (each **many-to-one**, single direction). Leave `method_comparison` unrelated.

---

## 4. Measures

Create these with **Modeling → New measure** (put them in `quality_scores` or a blank "Measures" table):

```DAX
Avg Quality Before = AVERAGE ( quality_scores[score_before] )
Avg Quality After  = AVERAGE ( quality_scores[score_after] )
Quality Gain       = [Avg Quality After] - [Avg Quality Before]

Total Repairs      = COUNTROWS ( repair_log )
Auto Repairs       = CALCULATE ( COUNTROWS ( repair_log ),
                       repair_log[decision] IN { "auto_applied", "approved" } )
Auto-Repair Rate   = DIVIDE ( [Auto Repairs], [Total Repairs] )
Rolled Back        = CALCULATE ( COUNTROWS ( repair_log ), repair_log[decision] = "rolled_back" )
Avg Confidence     = AVERAGE ( repair_log[confidence] )

Pending Reviews    = CALCULATE ( COUNTROWS ( review_queue ), review_queue[status] = "pending" )
Rows Quarantined   = SUM ( quality_scores[rows_quarantined] )

Anomalous Batches  = CALCULATE ( COUNTROWS ( batch_monitoring ),
                       batch_monitoring[source] = "run", batch_monitoring[is_anomaly] = 1 )
Drift Alerts       = CALCULATE ( COUNTROWS ( drift_checks ), drift_checks[drifted] = 1 )
```
Format `Avg Quality *` as numbers with 1 decimal and a `%` suffix, and `Auto-Repair Rate` as Percentage.

---

## 5. Pages and visuals

### Page 1: Overview
| Visual | Fields |
|---|---|
| 5 **Cards** | Avg Quality Before, Avg Quality After, Auto Repairs, Pending Reviews, Anomalous Batches |
| **Line chart**: quality over time | X: `Dates[Date]`; Y: Avg Quality Before, Avg Quality After |
| **Clustered bar**: issues by type | Y: `incidents[issue_type]`; X: Sum of `incidents[affected]` |
| **Donut**: what happened to repairs | Legend: `repair_log[decision]`; Values: Total Repairs |
| **Slicer** | `Dates[Date]` (between) |

### Page 2: Repairs and Review
| Visual | Fields |
|---|---|
| **Table**: repair log | `batch_date, order_id, column_name, issue_type, diagnosis, action, old_value, new_value, confidence, decision` |
| **Bar**: confidence by issue | Y: `issue_type`; X: Avg Confidence |
| **Table**: review queue | `review_queue` with filter `status = pending` |
| **Slicers** | `issue_type`, `decision` |
Conditional formatting on `confidence`: background color scale, red at 0, green at 1.

### Page 3: Monitoring
| Visual | Fields |
|---|---|
| **Line chart**: anomaly score vs threshold | X: `batch_date`; Y: `anomaly_score`, `threshold` (filter `source = run`) |
| **Line chart**: batch size | X: `batch_date`; Y: `row_count` (filter `source = run`) |
| **Table**: drift checks | `batch_date, column_name, psi, ks_pvalue, drifted` (filter `drifted = 1`) |
| **Table**: incidents | `batch_date, issue_type, column_name, diagnosis` |

### Page 4: AutoHeal vs Baseline
| Visual | Fields |
|---|---|
| **Clustered column**: cell accuracy | X: `scenario`; Y: `autoheal_cell_accuracy_pct`, `baseline_cell_accuracy_pct` |
| **Clustered column**: wrong values written | X: `scenario`; Y: `autoheal_wrong_cells`, `baseline_wrong_cells` |
| **Table** | `scenario, description, autoheal_status, baseline_status, rows_pending_review, batch_anomaly, drifted_columns` |
Blank baseline bars on the schema-drift days mean the baseline failed the batch; say so in a text box.

### Page 5: Evaluation (20 seeds)
Load `evaluation_summary`, `evaluation_by_fault` and `evaluation_by_scenario` (made by `python evaluate.py`). Leave them unrelated to `Dates`.

| Visual | Fields |
|---|---|
| **Cards** | `evaluation_summary[mean]`, one card per `metric` (filter `shop = steady`): Detection F1, Injected faults: fixed, False repair rate, MTTR |
| **Stacked bar**: what happened to each fault | Y: `evaluation_by_fault[issue_type]`; X: `fixed_pct`, `unknown_pct`, `held_pct`, `set_aside_pct`, `wrong_pct`, `missed_pct` |
| **Clustered bar**: AutoHeal vs normal cleaning | Y: `issue_type`; X: `fixed_pct`, `baseline_fixed_pct` |
| **Table**: limits | `evaluation_summary` filtered to metrics that start with "Alarm", with `shop` as columns |

### Page 6 (optional): Sales
Revenue and profit from `fact_orders` by `category` and `country`, to show the clean data in use.

---

## 6. Theme and finishing
- **View → Themes**: pick one theme and keep colours consistent (e.g. the same colour for "before" on every page).
- Add a title text box on each page: "AutoHeal: AI-Based Self-Healing Data Pipeline".
- Save as `dashboard/AutoHeal.pbix`. Keep the `.pbix` out of Git if it gets large, or commit it if under ~20 MB so teammates can open it.

## 7. Sharing
- Present from Power BI Desktop on your laptop, or share the `.pbix` file.
- Publishing to the web (Power BI Service) needs a Power BI Pro licence. Check whether your college Microsoft 365 account includes one.
