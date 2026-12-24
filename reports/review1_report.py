"""Review 1 prototype: inject issues into one day's orders, detect them, repair them.

    python reports/review1_report.py --date 2026-09-15

Writes to data/review1/:
  orders_<date>_dirty.csv     the file with injected issues
  orders_<date>_cleaned.csv   the repaired file
  quarantine_<date>.csv       rows that could not be repaired safely
  dashboard.json              every number shown on the dashboard
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.config import load_config
from pipeline.db import connect
from pipeline.faults import inject_faults
from pipeline.quality import price_in_usd, detect_issues, quality_score, repair

ISSUE_KEYS = {"Missing Value": "missing", "Duplicate Record": "duplicates",
              "Invalid Format": "invalid", "Outlier": "outliers"}
PRICE_BINS = list(range(0, 1001, 50))
PREVIEW_COLUMNS = ["order_id", "customer_id", "product_id", "quantity", "unit_price", "currency", "country"]


def price_histogram(df, rates):
    usd = price_in_usd(df, rates).dropna()
    counts, _ = np.histogram(usd.clip(upper=PRICE_BINS[-1] + 1), bins=PRICE_BINS + [np.inf])
    return [int(c) for c in counts]


def count_by(issues, issue_type):
    sub = issues[issues["issue_type"] == issue_type]
    return {str(k): int(v) for k, v in sub["column"].value_counts().items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default="2026-09-15")
    args = parser.parse_args()

    config = load_config()
    paths = config["paths"]
    rates = config["default_rates"]
    out = paths["raw_orders_dir"].parent.parent / "review1"
    out.mkdir(parents=True, exist_ok=True)

    with connect(paths["products_db"]) as conn:
        list_prices = pd.read_sql_query("SELECT product_id, list_price_usd FROM products", conn) \
            .set_index("product_id")["list_price_usd"]

    clean_source = pd.read_csv(paths["raw_orders_dir"] / f"orders_{args.date}.csv", dtype=str)
    dirty = inject_faults(clean_source)
    dirty_name = f"orders_{args.date}_dirty.csv"
    dirty.to_csv(out / dirty_name, index=False)

    before = detect_issues(dirty, list_prices, rates)
    repaired, quarantined, actions = repair(dirty, list_prices, rates)
    after = detect_issues(repaired, list_prices, rates)
    repaired.to_csv(out / f"orders_{args.date}_cleaned.csv", index=False)
    quarantined.to_csv(out / f"quarantine_{args.date}.csv", index=False)

    samples = before.drop_duplicates("issue_type").head(4)
    samples = pd.concat([samples, before.drop(samples.index).sample(4, random_state=1)]).sort_values("row")
    report = {
        "dataset": {"name": dirty_name, "records": len(dirty), "columns": dirty.shape[1],
                    "batch_date": args.date},
        "issues": {key: int((before["issue_type"] == name).sum()) for name, key in ISSUE_KEYS.items()},
        "issues_after": {key: int((after["issue_type"] == name).sum()) for name, key in ISSUE_KEYS.items()},
        "score": {"before": round(quality_score(dirty, before), 1), "after": round(quality_score(repaired, after), 1)},
        "rows_after": len(repaired),
        "missing_by_column": count_by(before, "Missing Value"),
        "invalid_by_column": count_by(before, "Invalid Format"),
        "price_hist": {"bins": PRICE_BINS, "before": price_histogram(dirty, rates),
                       "after": price_histogram(repaired, rates)},
        "samples": samples.astype(object).where(samples.notna(), None).to_dict("records"),
        "repairs": actions,
        "preview": repaired[PREVIEW_COLUMNS].head(5).to_dict("records"),
    }
    (out / "dashboard.json").write_text(json.dumps(report, indent=2))

    print(f"Dirty file     : {len(dirty)} rows -> {out / dirty_name}")
    print(f"Issues found   : {report['issues']}")
    print(f"Quality score  : {report['score']['before']}% -> {report['score']['after']}%")
    for a in actions:
        print(f"  {a['issue']:<17} {a['records_fixed']:>4}  {a['action']}")
    print(f"Issues after   : {report['issues_after']}")


if __name__ == "__main__":
    main()
