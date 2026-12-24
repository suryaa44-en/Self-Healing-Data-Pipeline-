"""Speed test: how long do AutoHeal and normal cleaning need for the same damaged data?

    python experiments/benchmark_speed.py                 2-3 minutes
    python experiments/benchmark_speed.py --full          also a day with 50,000 orders (about 5 minutes)
    python experiments/benchmark_speed.py my_table.csv    also time your own tables

Every case is timed 3 times and the middle time counts. Only the repair is timed: no reading of files,
internet, database or Power BI. The results are saved in data/evaluation/speed_*.csv.
"""
import argparse
import statistics
import sys
import tempfile
import time
from datetime import date
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.anydata.columns import learn
from pipeline.anydata.faults import damage, normal_cleaning
from pipeline.anydata.files import read_table
from pipeline.anydata.healer import Healer
from pipeline.baseline import rule_based_clean
from pipeline.config import PROJECT_ROOT, load_config
from pipeline.datagen import generate_orders_for_day, generate_products
from pipeline.faults import inject_faults, inject_near_duplicates
from pipeline.healing.engine import AutoHealEngine
from pipeline.healing.store import HealingStore

ORDERS_PER_DAY = [500, 2_000, 10_000]
VERY_BIG_DAY = 50_000
MAX_ROWS = 5000                 # as in evaluate_anydata.py
DAY = date(2026, 9, 1)
SEED = 100


def middle_time(work, repeats=3):
    seconds = []
    for _ in range(repeats):
        start = time.perf_counter()
        work()
        seconds.append(time.perf_counter() - start)
    return statistics.median(seconds)


def result(rows, autoheal, normal):
    return {"rows": rows, "autoheal_s": round(autoheal, 3), "autoheal_rows_per_s": round(rows / autoheal),
            "normal_s": round(normal, 3), "normal_rows_per_s": round(rows / normal)}


def damaged_orders(size, products, rates):
    """One day of generated orders with the same share of damage at every size (about 1 order in 5)."""
    orders = generate_orders_for_day(DAY, products, rates, SEED, size)
    orders = pd.read_csv(StringIO(orders.to_csv(index=False)), dtype=str).drop_duplicates()
    times = size // 500
    dirty = inject_faults(orders, SEED, missing=30 * times, duplicates=25 * times, invalid=30 * times, outliers=12 * times)
    return inject_near_duplicates(dirty, 8 * times, np.random.default_rng(SEED))


def time_shop(folder, sizes):
    config = load_config()
    config["paths"].update(metadata_db=folder / "metadata.db", warehouse_db=folder / "none.db",
                           anomaly_model=folder / "none.joblib")
    products = generate_products(config["generator"]["num_products"], SEED)
    rates = config["default_rates"]
    engine = AutoHealEngine(config, HealingStore(config["paths"]["metadata_db"]),
                            products.set_index("product_id")["list_price_usd"])
    rows = []
    for size in sizes:
        dirty = damaged_orders(size, products, rates)
        rows.append(result(len(dirty), middle_time(lambda: engine.heal(dirty, DAY, rates)),
                           middle_time(lambda: rule_based_clean(dirty))))
    return pd.DataFrame(rows)


def time_tables(files):
    rows = []
    for file in files:
        clean = read_table(file)
        if len(clean) > MAX_ROWS:
            clean = clean.sample(MAX_ROWS, random_state=SEED).sort_index()
        clean = clean.drop_duplicates().reset_index(drop=True)
        columns = learn(clean)
        dirty, _ = damage(clean, SEED)
        times = result(len(dirty), middle_time(lambda: Healer(dirty).run()),
                       middle_time(lambda: normal_cleaning(dirty, columns)))
        rows.append({"table": Path(file).stem, "columns": len(columns), **times})
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description="Time AutoHeal and normal cleaning")
    parser.add_argument("files", nargs="*", type=Path, help="more tables to time")
    parser.add_argument("--full", action="store_true", help=f"also time a day with {VERY_BIG_DAY:,} orders")
    args = parser.parse_args()
    pd.set_option("display.width", 200, "display.max_columns", 20)
    folder = load_config()["paths"]["evaluation_dir"]
    folder.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        shop = time_shop(Path(temp), ORDERS_PER_DAY + [VERY_BIG_DAY] * args.full)
    print("Shop orders, one damaged day\n", shop.to_string(index=False))
    shop.to_csv(folder / "speed_shop.csv", index=False)

    files = sorted((PROJECT_ROOT / "data" / "test_datasets").glob("*/*.csv")) + args.files
    if files:
        tables = time_tables(files)
        print("\nAny table\n", tables.to_string(index=False))
        tables.to_csv(folder / "speed_tables.csv", index=False)
    else:
        print("\nNo tables found in data/test_datasets. Give some files to time the general mode.")


if __name__ == "__main__":
    main()
