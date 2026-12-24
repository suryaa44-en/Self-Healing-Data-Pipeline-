"""Make a small slice of the REAL dataset (UCI Online Retail) ready for the full pipeline.

    python prepare_data/prepare_real_data.py --start 2011-11-01 --days 14

Needs data/uci/online_retail.csv (made the first time you run experiments/test_real_data.py --xlsx ...).
Writes, into data/uci_small/raw/:
  * one orders file per day that the shop was open (orders_YYYY-MM-DD.csv)
  * a product database with each product's usual price
The shop was closed on Saturdays, so those days have no file (the pipeline will report them).
"""
import argparse
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.config import PROJECT_ROOT, load_config
from pipeline.datagen import write_products_db
from pipeline.real_data import convert, load
from pipeline.transformation import ORDER_COLUMNS

CSV_PATH = PROJECT_ROOT / "data" / "uci" / "online_retail.csv"
CONFIG_PATH = PROJECT_ROOT / "config" / "uci_small.yaml"
COST_SHARE = 0.6    # the dataset has no cost prices; we assume cost = 60% of the usual price


def main():
    parser = argparse.ArgumentParser(description="Prepare a small slice of the real dataset")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2011, 11, 1))
    parser.add_argument("--days", type=int, default=14)
    args = parser.parse_args()
    if not CSV_PATH.exists():
        raise SystemExit("data/uci/online_retail.csv not found. Run first: "
                         "python experiments/test_real_data.py --xlsx \"path/to/Online Retail.xlsx\"")

    config = load_config(CONFIG_PATH)
    # start clean: remove anything from an earlier run
    shutil.rmtree(PROJECT_ROOT / "data" / "uci_small", ignore_errors=True)

    orders, list_prices = convert(load(CSV_PATH))
    products = pd.DataFrame({"product_id": list_prices.index, "product_name": list_prices.index,
                             "category": "Retail", "list_price_usd": list_prices.round(2).values})
    products["cost_price_usd"] = (products["list_price_usd"] * COST_SHARE).round(2)
    write_products_db(products, config["paths"]["products_db"])

    out_dir = config["paths"]["raw_orders_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for i in range(args.days):
        day = (args.start + timedelta(days=i)).isoformat()
        one_day = orders[orders["day"] == day]
        if len(one_day) == 0:
            print(f"  {day}: shop closed, no file")
            continue
        one_day[ORDER_COLUMNS].to_csv(out_dir / f"orders_{day}.csv", index=False)
        total += len(one_day)
        print(f"  {day}: {len(one_day):,} orders")
    print(f"Wrote {total:,} real orders and {len(products):,} products to {out_dir.parent}")


if __name__ == "__main__":
    main()
