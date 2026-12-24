"""Test AutoHeal on a real dataset: UCI Online Retail (a UK online shop, 2010-2011).

    python experiments/test_real_data.py --xlsx "path/to/Online Retail.xlsx"    # first time (converts to CSV)
    python experiments/test_real_data.py                                          # afterwards

Part A - real mess:  heal every real day as it is; count what was found and fixed, and how fast.
Part B - accuracy:   take the clean rows of 20 real days, break them on purpose, and compare
                     AutoHeal with rule-based cleaning against the known correct data.
Part C - bad days:   train the anomaly detector on the first 180 real days and check the rest.
Results are saved in data/uci/.
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.baseline import rule_based_clean
from pipeline.config import PROJECT_ROOT, load_config
from pipeline.evaluation import score_against_truth
from pipeline.exceptions import SchemaValidationError
from pipeline.faults import scenario_mixed_quality
from pipeline.healing.detection import BatchAnomalyModel, find_near_duplicates
from pipeline.healing.engine import AutoHealEngine
from pipeline.healing.store import HealingStore
from pipeline.quality import detect_issues
from pipeline.real_data import RATES, convert, load
from pipeline.transformation import ORDER_COLUMNS

DATA_DIR = PROJECT_ROOT / "data" / "uci"
CSV_PATH = DATA_DIR / "online_retail.csv"


def make_engine():
    """An AutoHeal engine that keeps its records in data/uci/ (starts empty each run)."""
    config = load_config()
    config["paths"]["metadata_db"] = DATA_DIR / "metadata.db"
    config["healing"]["check_country_currency"] = False     # this UK shop charges every country in pounds
    config["paths"]["warehouse_db"] = DATA_DIR / "no_warehouse.db"     # no history needed for this test
    config["paths"]["anomaly_model"] = DATA_DIR / "anomaly_model.joblib"
    if config["paths"]["metadata_db"].exists():
        config["paths"]["metadata_db"].unlink()
    return config, HealingStore(config["paths"]["metadata_db"])


def count_decisions(repairs):
    counts = {"auto_applied": 0, "pending_review": 0, "quarantined": 0, "rolled_back": 0}
    for r in repairs:
        if r["decision"] in counts:
            counts[r["decision"]] += 1
    return counts


def part_a(days, frames, engine):
    print("\nA. Healing every real day as it is")
    rows = []
    issue_totals = {}
    features = {}       # the 8 day-summary numbers, reused in part C
    for i in range(len(days)):
        day = days[i]
        start = time.perf_counter()
        result = engine.heal(frames[day][ORDER_COLUMNS], day, RATES)
        seconds = time.perf_counter() - start
        features[day] = result.features

        row = {"day": day, "seconds": round(seconds, 3)}
        row.update(result.summary)
        row.update(count_decisions(result.repairs))
        rows.append(row)
        for r in result.repairs:
            key = (r["issue_type"], r["decision"])
            issue_totals[key] = issue_totals.get(key, 0) + 1
        if (i + 1) % 50 == 0:
            print(f"    {i + 1}/{len(days)} days done")

    table = pd.DataFrame(rows)
    table.to_csv(DATA_DIR / "part_a_daily.csv", index=False)
    total_rows = table["rows_in"].sum()
    total_seconds = table["seconds"].sum()
    print(f"    days: {len(table)}   order lines: {total_rows:,}   time: {total_seconds:.1f}s "
          f"({total_rows / total_seconds:,.0f} lines per second)")
    print(f"    quality before: {table['score_before'].mean():.1f}%   after: {table['score_after'].mean():.1f}%")
    print(f"    lines kept: {table['rows_out'].sum():,}   held for review: {table['rows_pending'].sum():,}   "
          f"quarantined: {table['rows_quarantined'].sum():,}")
    print("    repairs by issue and decision:")
    for key in sorted(issue_totals):
        print(f"      {key[0]:<18} {key[1]:<15} {issue_totals[key]:>7,}")
    return features


def clean_rows(frame, list_prices):
    """The rows of a real day with no detected problem and no near-duplicate: our 'truth'."""
    issues = detect_issues(frame, list_prices, RATES)
    bad = set()
    for row_number in issues["row"]:
        bad.add(row_number - 1)
    clean = frame.drop(index=list(bad))
    near = find_near_duplicates(clean, 120)
    clean = clean.drop(index=list(near["dup_index"]))
    return clean.reset_index(drop=True)


def part_b(days, frames, engine, list_prices):
    print("\nB. Accuracy: real clean rows, broken on purpose, then repaired")
    rng = np.random.default_rng(2026)
    test_days = days[-120::6]             # 20 days spread over the second half of the year
    rows = []
    for day in test_days:
        truth = clean_rows(frames[day][ORDER_COLUMNS], list_prices)
        dirty, truth = scenario_mixed_quality(truth, rng)
        healed = engine.heal(dirty, day, RATES).orders
        try:
            baseline = rule_based_clean(dirty)
        except SchemaValidationError:
            baseline = None
        row = {"day": day, "rows": len(truth)}
        heal_score = score_against_truth(healed, truth)
        base_score = score_against_truth(baseline, truth)
        for key in heal_score:
            row["autoheal_" + key] = heal_score[key]
            row["baseline_" + key] = base_score[key]
        rows.append(row)

    table = pd.DataFrame(rows)
    table.to_csv(DATA_DIR / "part_b_accuracy.csv", index=False)
    print(f"    days tested: {len(table)}   order lines: {table['rows'].sum():,}")
    print(f"    {'':<22}{'AutoHeal':>10}{'Rule-based':>12}")
    print(f"    {'cell accuracy':<22}{table['autoheal_cell_accuracy_pct'].mean():>9.2f}%"
          f"{table['baseline_cell_accuracy_pct'].mean():>11.2f}%")
    print(f"    {'wrong values written':<22}{table['autoheal_wrong_cells'].sum():>10,}"
          f"{table['baseline_wrong_cells'].sum():>12,}")
    print(f"    {'duplicate orders left':<22}{table['autoheal_spurious_rows'].sum():>10,}"
          f"{table['baseline_spurious_rows'].sum():>12,}")
    print(f"    {'rows kept':<22}{table['autoheal_rows_retained_pct'].mean():>9.2f}%"
          f"{table['baseline_rows_retained_pct'].mean():>11.2f}%")
    print(f"    {'marked unknown':<22}{table['autoheal_unknown_cells'].sum():>10,}")
    return table


def part_c(days, features):
    print("\nC. Bad-day detection: trained on the first 180 real days, checking the rest")
    history = []
    for day in days[:180]:
        row = {"batch_date": day}
        row.update(features[day])
        history.append(row)
    model = BatchAnomalyModel.fit(pd.DataFrame(history))
    flagged = []
    for day in days[180:]:
        result = model.score(features[day], day)
        if result["is_anomaly"]:
            flagged.append((day, result["detected_by"], result["unusual_features"]))
    print(f"    days checked: {len(days) - 180}   flagged: {len(flagged)}")
    for day, how, unusual in flagged[:12]:
        print(f"      {day}  {how:<27} {unusual}")
    return flagged


def main():
    parser = argparse.ArgumentParser(description="Test AutoHeal on the UCI Online Retail dataset")
    parser.add_argument("--xlsx", help="path to 'Online Retail.xlsx' (only needed the first time)")
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CSV_PATH.exists():
        if not args.xlsx:
            raise SystemExit("First run: give --xlsx with the path to 'Online Retail.xlsx' "
                             "(download: https://archive.ics.uci.edu/dataset/352/online+retail)")
        print("Converting Excel to CSV (one time, about a minute)...")
        pd.read_excel(args.xlsx, dtype={"InvoiceNo": str, "StockCode": str}).to_csv(CSV_PATH, index=False)

    orders, list_prices = convert(load(CSV_PATH))
    frames = {}
    for day, frame in orders.groupby("day"):
        frames[day] = frame.reset_index(drop=True)
    days = sorted(frames.keys())
    print(f"Real data: {len(orders):,} order lines over {len(days)} days, {len(list_prices):,} products")

    config, store = make_engine()
    engine = AutoHealEngine(config, store, list_prices, model=None)
    features = part_a(days, frames, engine)
    part_b(days, frames, engine, list_prices)
    part_c(days, features)
    print(f"\nSaved: {DATA_DIR / 'part_a_daily.csv'}, {DATA_DIR / 'part_b_accuracy.csv'}")


if __name__ == "__main__":
    main()
