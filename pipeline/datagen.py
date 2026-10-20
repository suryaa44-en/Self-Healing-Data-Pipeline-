"""Synthetic e-commerce data generator.

Produces:
  * a product catalogue in a SQLite "source system" database
  * one orders CSV per day (orders_YYYY-MM-DD.csv)

Normal data deliberately contains a little real-world dirt (a few missing
payment methods and duplicate rows) so the cleaning step has work to do.
Seeds are derived from (seed, day) so every day is reproducible on its own.
"""
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

CATEGORIES = {  # category -> (min, max) list price in USD
    "Electronics": (50, 900),
    "Books": (5, 40),
    "Clothing": (10, 120),
    "Home & Kitchen": (15, 300),
    "Sports": (10, 250),
}
COUNTRIES = ["India", "USA", "UK", "Germany", "France"]
COUNTRY_WEIGHTS = [0.40, 0.25, 0.15, 0.10, 0.10]
COUNTRY_CURRENCY = {"India": "INR", "USA": "USD", "UK": "GBP", "Germany": "EUR", "France": "EUR"}
PAYMENT_METHODS = ["card", "upi", "netbanking", "wallet", "cod"]
STATUSES = ["completed", "cancelled", "returned"]
STATUS_WEIGHTS = [0.90, 0.06, 0.04]

MISSING_PAYMENT_RATE = 0.005
DUPLICATE_ROW_RATE = 0.002


def generate_products(num_products: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    categories = list(CATEGORIES)
    rows = []
    for i in range(1, num_products + 1):
        category = categories[(i - 1) % len(categories)]
        low, high = CATEGORIES[category]
        list_price = round(float(rng.uniform(low, high)), 2)
        rows.append({
            "product_id": f"P{i:03d}",
            "product_name": f"{category} Item {i}",
            "category": category,
            "list_price_usd": list_price,
            "cost_price_usd": round(list_price * float(rng.uniform(0.55, 0.80)), 2),
        })
    return pd.DataFrame(rows)


def generate_orders_for_day(day: date, products: pd.DataFrame, rates: dict, seed: int,
                            base_orders: int) -> pd.DataFrame:
    rng = np.random.default_rng([seed, day.toordinal()])
    weekend_boost = 1.3 if day.weekday() >= 5 else 1.0
    n = int(rng.poisson(base_orders * weekend_boost))

    product_idx = rng.integers(0, len(products), n)
    countries = rng.choice(COUNTRIES, n, p=COUNTRY_WEIGHTS)
    currencies = np.array([COUNTRY_CURRENCY[c] for c in countries])
    fx = np.array([rates[c] for c in currencies])
    discount = rng.uniform(0.90, 1.05, n)
    unit_price = np.round(products["list_price_usd"].to_numpy()[product_idx] * fx * discount, 2)
    seconds = np.sort(rng.integers(0, 24 * 3600, n))
    start = datetime.combine(day, datetime.min.time())

    orders = pd.DataFrame({
        "order_id": [f"ORD-{day:%Y%m%d}-{i:05d}" for i in range(1, n + 1)],
        "customer_id": [f"CUST-{c:05d}" for c in rng.integers(1, 5000, n)],
        "product_id": products["product_id"].to_numpy()[product_idx],
        "quantity": rng.choice([1, 1, 1, 2, 2, 3, 4, 5], n),
        "unit_price": unit_price,
        "currency": currencies,
        "order_timestamp": [(start + timedelta(seconds=int(s))).isoformat() for s in seconds],
        "country": countries,
        "payment_method": rng.choice(PAYMENT_METHODS, n).astype(object),
        "status": rng.choice(STATUSES, n, p=STATUS_WEIGHTS),
    })

    missing = rng.random(n) < MISSING_PAYMENT_RATE
    orders.loc[missing, "payment_method"] = None
    dupes = orders.sample(n=max(1, int(n * DUPLICATE_ROW_RATE)), random_state=int(rng.integers(1 << 31)))
    return pd.concat([orders, dupes]).sort_values("order_timestamp", kind="stable").reset_index(drop=True)


def write_products_db(products: pd.DataFrame, db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        products.to_sql("products", conn, if_exists="replace", index=False)


def generate(config: dict, start: date, days: int) -> list[Path]:
    gen = config["generator"]
    paths = config["paths"]
    products = generate_products(gen["num_products"], gen["seed"])
    write_products_db(products, paths["products_db"])

    out_dir = paths["raw_orders_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        orders = generate_orders_for_day(day, products, config["default_rates"], gen["seed"],
                                         gen["base_orders_per_day"])
        path = out_dir / f"orders_{day.isoformat()}.csv"
        orders.to_csv(path, index=False)
        written.append(path)
    return written
