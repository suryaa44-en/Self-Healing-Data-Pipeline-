"""Phase 2 demonstration: AutoHeal vs conventional rule-based cleaning on fault scenarios.

    python experiments/run_experiment.py                 # Spark for history profiling
    python experiments/run_experiment.py --engine pandas

Steps:
  1. Reset generated data and create 180 normal days plus 6 scenario days
  2. Run the pipeline over the normal days (warehouse history for drift checks)
  3. Profile the history and train the batch anomaly detector (PySpark)
  4. Run each scenario day through the self-healing pipeline. Only schema mappings are
     approved by a simulated reviewer, so the learning step can be shown; row-level
     reviews stay pending, as a real reviewer would decide them.
  5. Clean the same dirty files with the rule-based baseline and score both against truth
  6. Export everything for Power BI
"""
import argparse
import logging
import shutil
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from prepare_data.build_baseline import build, count_false_alarms
from pipeline.powerbi import build_dashboard_once, export_tables
from pipeline.ai_dashboard import update_sales_ai_dashboard
from pipeline.baseline import rule_based_clean
from pipeline.config import load_config
from pipeline.dag import build_pipeline
from pipeline.datagen import generate
from pipeline.db import connect
from pipeline.evaluation import score_against_truth
from pipeline.exceptions import SchemaValidationError
from pipeline.faults import SCENARIOS
from pipeline.healing.store import SCHEMA_DRIFT, HealingStore
from pipeline.logging_utils import setup_logging
from pipeline.transformation import ORDER_COLUMNS

HISTORY_START = date(2026, 4, 4)
HISTORY_DAYS = 180             # the anomaly detector was measured best at 180 days of history
SCENARIO_START = date(2026, 10, 1)


def no_wait(seconds):
    """Used instead of time.sleep so retries don't slow the experiment down."""
    return None


def reset(config):
    p = config["paths"]
    for d in [p["warehouse_db"].parent, p["metadata_db"].parent, p["anomaly_model"].parent, p["powerbi_dir"],
              p["truth_dir"], p["raw_orders_dir"]]:
        shutil.rmtree(d, ignore_errors=True)


def prepare_scenarios(config, seed):
    rng = np.random.default_rng(seed)
    days = []
    config["paths"]["truth_dir"].mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(SCENARIOS):
        day = (SCENARIO_START + timedelta(days=i)).isoformat()
        raw_path = config["paths"]["raw_orders_dir"] / f"orders_{day}.csv"
        clean = pd.read_csv(raw_path, dtype=str).drop_duplicates().reset_index(drop=True)
        dirty, truth = SCENARIOS[name][1](clean, rng)
        truth.to_csv(config["paths"]["truth_dir"] / f"orders_{day}.csv", index=False)
        dirty.to_csv(raw_path, index=False)
        days.append((day, name))
    return days


def warehouse_orders(config, day):
    sql = "SELECT " + ", ".join(ORDER_COLUMNS) + " FROM fact_orders WHERE batch_date = ?"
    with connect(config["paths"]["warehouse_db"]) as conn:
        df = pd.read_sql_query(sql, conn, params=(day,))
    if len(df) == 0:
        return None
    return df


def run_day(pipeline, config, store, day):
    result = pipeline.run(day, config)
    if result.status == "needs_review":
        pending = store.pending(day)
        schema = pending[pending["issue_type"] == SCHEMA_DRIFT]
        for i in range(len(schema)):
            print(f"    [simulated reviewer] approves mapping '{schema['proposed_value'].iloc[i]}' -> "
                  f"'{schema['column_name'].iloc[i]}' (confidence {schema['confidence'].iloc[i]:.2f})")
        store.decide(schema["id"].tolist(), "approved")
        result = pipeline.run(day, config)
    return result.status


def main():
    parser = argparse.ArgumentParser(description="Run the Phase 2 AutoHeal experiment")
    parser.add_argument("--engine", choices=["spark", "pandas"], default="spark")
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()

    config = load_config()
    config["powerbi"]["auto_export"] = False   # 186 runs: export once at the end instead of after every run
    config["learning"]["auto_retrain"] = False # the experiment trains the detector itself in step 3 (with Spark)
    reset(config)
    setup_logging(config["paths"]["log_dir"]).setLevel(logging.ERROR)
    store = HealingStore(config["paths"]["metadata_db"])
    pipeline = build_pipeline(config, sleep=no_wait)

    print(f"1. Generating {HISTORY_DAYS} normal days + {len(SCENARIOS)} scenario days")
    generate(config, HISTORY_START, HISTORY_DAYS + len(SCENARIOS))
    scenario_days = prepare_scenarios(config, args.seed)

    print("2. Running the pipeline over the normal history")
    for i in range(HISTORY_DAYS):
        pipeline.run((HISTORY_START + timedelta(days=i)).isoformat(), config)

    print(f"3. Profiling history and training the anomaly detector ({args.engine})")
    t0 = time.perf_counter()
    history, model = build(config, HISTORY_START, HISTORY_START + timedelta(days=HISTORY_DAYS - 1), args.engine)
    false_alarms = count_false_alarms(model, history)
    print(f"    {HISTORY_DAYS} batches profiled in {time.perf_counter() - t0:.1f}s; "
          f"false alarms on normal history: {false_alarms}/{HISTORY_DAYS}")
    pipeline = build_pipeline(config, sleep=no_wait)

    print("4. Running fault scenarios through AutoHeal")
    rows = []
    for day, name in scenario_days:
        print(f"  {day}  {name}: {SCENARIOS[name][0]}")
        status = run_day(pipeline, config, store, day)
        q = store.query("SELECT * FROM quality_scores WHERE batch_date = ? ORDER BY rowid DESC LIMIT 1", (day,))
        bf = store.query("SELECT is_anomaly, detected_by, unusual_features FROM batch_features "
                         "WHERE batch_date = ? AND source = 'run' ORDER BY rowid DESC LIMIT 1", (day,))
        drift = store.query("SELECT column_name FROM drift_checks WHERE batch_date = ? AND drifted = 1 "
                            "AND run_id = (SELECT run_id FROM quality_scores WHERE batch_date = ? "
                            "ORDER BY rowid DESC LIMIT 1)", (day, day))

        truth = pd.read_csv(config["paths"]["truth_dir"] / f"orders_{day}.csv", dtype=str)
        dirty = pd.read_csv(config["paths"]["raw_orders_dir"] / f"orders_{day}.csv", dtype=str)
        try:
            baseline_out = rule_based_clean(dirty)
        except SchemaValidationError:
            baseline_out = None
        heal = score_against_truth(warehouse_orders(config, day), truth)
        base = score_against_truth(baseline_out, truth)

        row = {"batch_date": day, "scenario": name, "description": SCENARIOS[name][0], "autoheal_status": status,
               "quality_before": None, "quality_after": None, "auto_repairs": None, "rows_pending_review": None,
               "rows_quarantined": None, "batch_anomaly": False, "anomaly_detected_by": None,
               "anomaly_features": None}
        if len(q) > 0:
            row["quality_before"] = q["score_before"].iloc[0]
            row["quality_after"] = q["score_after"].iloc[0]
            row["auto_repairs"] = int(q["auto_repairs"].iloc[0])
            row["rows_pending_review"] = int(q["rows_pending"].iloc[0])
            row["rows_quarantined"] = int(q["rows_quarantined"].iloc[0])
        if len(bf) > 0:
            row["batch_anomaly"] = bool(bf["is_anomaly"].iloc[0])
            row["anomaly_detected_by"] = bf["detected_by"].iloc[0]
            row["anomaly_features"] = bf["unusual_features"].iloc[0]
        row["drifted_columns"] = ", ".join(drift["column_name"])
        for key in heal:
            row["autoheal_" + key] = heal[key]
        if baseline_out is None:
            row["baseline_status"] = "failed (schema)"
        else:
            row["baseline_status"] = "success"
        for key in base:
            row["baseline_" + key] = base[key]
        rows.append(row)

    results = pd.DataFrame(rows)
    out = config["paths"]["powerbi_dir"]
    files = export_tables(config)
    results.to_csv(out / "method_comparison.csv", index=False)
    build_dashboard_once(config)
    update_sales_ai_dashboard(config)

    pd.set_option("display.width", 220, "display.max_columns", 30)
    print("\n5. AutoHeal (A) vs rule-based baseline (B), scored against ground truth")
    view = results[["batch_date", "scenario", "autoheal_status", "quality_before", "quality_after",
                    "rows_pending_review", "batch_anomaly", "drifted_columns",
                    "autoheal_rows_retained_pct", "baseline_rows_retained_pct",
                    "autoheal_cell_accuracy_pct", "baseline_cell_accuracy_pct",
                    "autoheal_wrong_cells", "baseline_wrong_cells", "autoheal_unknown_cells",
                    "autoheal_spurious_rows", "baseline_spurious_rows"]]
    view.columns = ["date", "scenario", "A status", "A q.before", "A q.after", "A pending", "anomaly", "drift",
                    "A rows%", "B rows%", "A cell%", "B cell%", "A wrong", "B wrong", "A unknown", "A extra",
                    "B extra"]
    print(view.to_string(index=False))
    print(f"\n6. Exported {len(files) + 1} CSV tables to {out}")


if __name__ == "__main__":
    main()
