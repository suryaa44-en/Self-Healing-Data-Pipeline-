"""Phase 3 evaluation: repeat the fault experiment with many random seeds and measure the promised metrics.

    python experiments/evaluate.py                    # 20 seeds (5-7 minutes)
    python experiments/evaluate.py --seeds 5          # quick check

Every seed is a different shop (other products, orders and damage) in its own temporary
folder, so your own data is not touched. For each seed:
  1. Make 180 past days and train the bad-day detector on them
  2. Run 21 healthy days through the pipeline (any alarm here is a false alarm)
  3. Damage 14 of those days and run them again. Before each one the warehouse is put back
     to healthy, so one damaged day cannot affect the next.
  4. Compare AutoHeal's log with the answer key, and clean the same files the normal way

Two kinds of shop:
  steady  as in experiments/run_experiment.py. Gets each of the 6 planned scenarios twice, plus the "subtle"
          one twice (errors that look normal; reported separately).
  varied  also has festival, sale and slow days. Tests the whole-day alarms only, so it gets the
          price rise and the lost orders 7 times each. Festivals and sales are in the calendar;
          slow days are not, because nobody knows them in advance.
Results go to data/evaluation/ and to the Power BI folder.
"""
import argparse
import logging
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")    # one thread per worker, so the workers don't fight for the CPU

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from prepare_data.build_baseline import build
from pipeline.baseline import rule_based_clean
from pipeline.config import load_config
from pipeline.dag import build_pipeline
from pipeline.datagen import generate, special_day
from pipeline.evaluation import score_against_truth
from pipeline.exceptions import SchemaValidationError
from pipeline.faults import HARD_SCENARIOS, SCENARIOS
from pipeline.healing.store import SCHEMA_DRIFT, HealingStore
from pipeline.logging_utils import get_logger
from pipeline.metrics import baseline_fixed, natural_labels, score_faults
from pipeline.results import by_fault_type, by_scenario, summarise
from experiments.run_experiment import no_wait, warehouse_orders

HISTORY_START = date(2026, 4, 4)
HISTORY_DAYS = 180
TEST_START = HISTORY_START + timedelta(days=HISTORY_DAYS)
WARMUP_DAYS = 7          # healthy days before the first damaged one (the drift check looks back 7 days)
FIRST_SEED = 100         # not the seeds used while building AutoHeal (42 and 2026)
RATE_WOBBLE = 0.02       # exchange rates differ by up to 2% from the ones the shop used

ALL_SCENARIOS = {**SCENARIOS, **HARD_SCENARIOS}
TO_RUN = {"steady": list(ALL_SCENARIOS) * 2, "varied": ["price_drift", "volume_drop"] * 7}    # 14 damaged days each
TEST_DAYS = WARMUP_DAYS + 14


class Shop:
    """One generated shop: its settings, its pipeline and its folder."""

    def __init__(self, folder, seed, kind):
        self.seed = seed
        self.kind = kind
        self.config = load_config()
        paths = self.config["paths"]
        for name in paths:
            paths[name] = Path(folder) / name / paths[name].name
        self.config["generator"]["seed"] = seed
        self.config["generator"]["special_days"] = kind == "varied"
        self.config["powerbi"]["auto_export"] = False
        self.config["learning"]["auto_retrain"] = False
        self.config["calendar"] = {}
        for i in range(HISTORY_DAYS + TEST_DAYS):
            day = HISTORY_START + timedelta(days=i)
            if self.day_kind(day) in ["festival", "sale"]:
                self.config["calendar"][day] = self.day_kind(day)
        self.store = HealingStore(paths["metadata_db"])
        self.pipeline = build_pipeline(self.config, sleep=no_wait)
        self.pipeline.tasks["extract_exchange_rates"].fn = self.offline_rates

    def day_kind(self, day):
        if self.kind == "varied":
            return special_day(day, self.seed)
        return "ordinary"

    def offline_rates(self, ctx):
        """Used instead of the exchange-rate website, so the results can be repeated exactly."""
        rng = np.random.default_rng([self.seed, date.fromisoformat(ctx.batch_date).toordinal(), 7])
        rates = {}
        for currency in self.config["default_rates"]:
            rates[currency] = self.config["default_rates"][currency] * (1 + rng.uniform(-RATE_WOBBLE, RATE_WOBBLE))
        rates["USD"] = 1.0
        return {"base": "USD", "rates": rates, "source": "offline"}

    def orders_file(self, day):
        return self.config["paths"]["raw_orders_dir"] / f"orders_{day}.csv"


def run_with_reviewer(shop, day, labels):
    """Run one day. If a renamed column needs approval, a simulated person who knows the right
    answer decides, and the day runs again. Returns (result, machine seconds, approval needed)."""
    result = shop.pipeline.run(day, shop.config)
    if result.status != "needs_review":
        return result, result.duration_s, False
    first_seconds = result.duration_s
    right = [(x["column"], x["source"]) for x in labels if x["issue_type"] == SCHEMA_DRIFT]
    for item in shop.store.pending(day).to_dict("records"):
        if item["issue_type"] == SCHEMA_DRIFT:
            if (item["column_name"], item["proposed_value"]) in right:
                shop.store.decide([item["id"]], "approved")
            else:
                shop.store.decide([item["id"]], "rejected")
    result = shop.pipeline.run(day, shop.config)
    return result, first_seconds + result.duration_s, True


def run_and_score(shop, day, scenario, labels, truth):
    """Run one day and compare it with the answer key.
    Returns (row for the runs table, list of faults, list of false detections)."""
    result, seconds, approval = run_with_reviewer(shop, day.isoformat(), labels)
    run_id = (result.run_id,)
    repairs = shop.store.query("SELECT * FROM repair_log WHERE run_id = ?", run_id)
    repairs = repairs.astype(object).where(repairs.notna(), None).to_dict("records")
    faults, false_detections, counts = score_faults(labels, repairs, truth)

    # what the whole-day checks said, and which numbers they named, e.g. "unit_price_usd {"row_count": -5.1}"
    detector = shop.store.query("SELECT unusual_features FROM batch_features WHERE run_id = ? AND is_anomaly = 1",
                                run_id)
    drift = shop.store.query("SELECT column_name FROM drift_checks WHERE run_id = ? AND drifted = 1", run_id)
    named = " ".join(list(drift["column_name"]) + list(detector["unusual_features"]))

    heal = shop.store.query("SELECT duration_s FROM task_runs WHERE run_id = ? AND task_name = 'heal_orders'", run_id)
    rows = shop.store.query("SELECT rows_in, rows_pending FROM quality_scores WHERE run_id = ?", run_id)
    row = {"batch_date": day.isoformat(), "scenario": scenario, "day_kind": shop.day_kind(day),
           "status": result.status, "needed_approval": approval, "recovery_s": seconds, "run_s": result.duration_s,
           "heal_s": heal["duration_s"].sum(), "rows_in": rows["rows_in"].sum(),
           "rows_pending": rows["rows_pending"].sum(), "detector_alarm": len(detector) > 0,
           "drift_alarm": len(drift) > 0, "named": named}
    row.update(counts)
    for f in faults + false_detections:
        f["scenario"] = scenario
        f["batch_date"] = day.isoformat()
    return row, faults, false_detections


def damage_day(shop, day, scenario, rng):
    """Damage one orders file. Returns (answer key, truth)."""
    clean = pd.read_csv(shop.orders_file(day), dtype=str).drop_duplicates().reset_index(drop=True)
    labels = []
    dirty, truth = ALL_SCENARIOS[scenario][1](clean, rng, labels)
    dirty.to_csv(shop.orders_file(day), index=False)

    # payment methods that were missing already also belong in the answer key
    known = [(x["order_id"], x["column"]) for x in labels]
    for label in natural_labels(truth):
        if (label["order_id"], label["column"]) not in known:
            labels.append(label)
    return labels, truth


def add_comparison(shop, day, row, faults, truth):
    """Clean the same damaged file the normal way, and score both results against the truth."""
    healed = None
    if row["status"] == "success":
        healed = warehouse_orders(shop.config, day.isoformat())
    try:
        normal = rule_based_clean(pd.read_csv(shop.orders_file(day), dtype=str))
    except SchemaValidationError:
        normal = None
    row["baseline_failed"] = normal is None
    for name, output in [("autoheal", healed), ("baseline", normal)]:
        score = score_against_truth(output, truth)
        row[name + "_cell_accuracy_pct"] = score["cell_accuracy_pct"]
        row[name + "_wrong_cells"] = score["wrong_cells"]

    truth_by_id = truth.drop_duplicates("order_id").set_index("order_id")
    normal_by_id = None
    if normal is not None:
        normal_by_id = normal.drop_duplicates("order_id").set_index("order_id")
    for f in faults:
        f["baseline_fixed"] = baseline_fixed(normal_by_id, f, truth_by_id)


def evaluate_seed(job):
    """Everything for one seed and one kind of shop. Runs in its own process.
    Returns three tables: runs, faults, false detections."""
    seed, kind = job
    get_logger().setLevel(logging.CRITICAL)
    runs = []
    faults = []
    false_detections = []
    with tempfile.TemporaryDirectory(prefix="autoheal_eval_", ignore_cleanup_errors=True) as folder:
        shop = Shop(folder, seed, kind)
        generate(shop.config, HISTORY_START, HISTORY_DAYS + TEST_DAYS)
        build(shop.config, HISTORY_START, TEST_START - timedelta(days=1), "pandas")

        # healthy days
        for i in range(TEST_DAYS):
            day = TEST_START + timedelta(days=i)
            orders = pd.read_csv(shop.orders_file(day), dtype=str)
            row, found, wrong = run_and_score(shop, day, "healthy", natural_labels(orders), orders)
            runs.append(row)
            faults += found
            false_detections += wrong

        # damaged days, in a random order
        warehouse = shop.config["paths"]["warehouse_db"]
        healthy_copy = Path(folder) / "healthy_warehouse.db"
        shutil.copy(warehouse, healthy_copy)
        rng = np.random.default_rng([seed, 1])
        scenarios = rng.permutation(TO_RUN[kind])
        for i in range(len(scenarios)):
            day = TEST_START + timedelta(days=WARMUP_DAYS + i)
            labels, truth = damage_day(shop, day, str(scenarios[i]), rng)
            shutil.copy(healthy_copy, warehouse)
            row, found, wrong = run_and_score(shop, day, str(scenarios[i]), labels, truth)
            add_comparison(shop, day, row, found, truth)
            runs.append(row)
            faults += found
            false_detections += wrong

    tables = [pd.DataFrame(runs), pd.DataFrame(faults),
              pd.DataFrame(false_detections, columns=["order_id", "column", "issue_type", "decision", "scenario",
                                                      "batch_date"])]
    for table in tables:
        table.insert(0, "seed", seed)
        table.insert(0, "shop", kind)
    return tables


def run_all(seeds, workers):
    """Evaluate every seed with both shops, several at the same time. Returns the three tables, joined."""
    jobs = [(seed, kind) for seed in seeds for kind in ["steady", "varied"]]
    started = time.perf_counter()
    results = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for tables in pool.map(evaluate_seed, jobs):
            results.append(tables)
            print(f"  {len(results)}/{len(jobs)} done ({time.perf_counter() - started:.0f}s)", flush=True)
    return [pd.concat([r[i] for r in results], ignore_index=True) for i in range(3)]


def main():
    parser = argparse.ArgumentParser(description="Evaluate AutoHeal over many random seeds")
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--workers", type=int, default=8, help="how many to run at the same time")
    args = parser.parse_args()

    runs, faults, false_detections = run_all(range(FIRST_SEED, FIRST_SEED + args.seeds), args.workers)
    results = {"evaluation_summary": summarise(runs, faults, false_detections),
               "evaluation_by_fault": by_fault_type(faults, false_detections),
               "evaluation_by_scenario": by_scenario(runs),
               "evaluation_runs": runs,
               "details_faults": faults,                        # every single fault, to look into mistakes
               "details_false_detections": false_detections}

    paths = load_config()["paths"]
    paths["evaluation_dir"].mkdir(parents=True, exist_ok=True)
    paths["powerbi_dir"].mkdir(parents=True, exist_ok=True)
    for name in results:
        file = paths["evaluation_dir"] / f"{name}.csv"
        results[name].to_csv(file, index=False)
        if name.startswith("evaluation_"):
            shutil.copy(file, paths["powerbi_dir"])

    pd.set_option("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 70)
    for name in ["evaluation_summary", "evaluation_by_fault", "evaluation_by_scenario"]:
        print(f"\n{name}\n{results[name].to_string(index=False)}")
    print(f"\n{len(runs)} pipeline days. Tables saved in {paths['evaluation_dir']}")


if __name__ == "__main__":
    main()
