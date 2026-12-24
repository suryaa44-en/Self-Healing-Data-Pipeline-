"""Make realistic fake shop data.

Creates:
  * a product list in a small SQLite database (the "source system")
  * one orders CSV file per day (orders_YYYY-MM-DD.csv)

Normal days already contain a little real-world mess (a few missing payment methods
and duplicate rows), so cleaning has something to do. Each day uses its own random
seed, so every day can be rebuilt exactly.
"""
import sqlite3
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

CATEGORIES = {  # category -> (lowest, highest) list price in USD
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

MISSING_PAYMENT_RATE = 0.005   # 0.5% of orders have no payment method
DUPLICATE_ROW_RATE = 0.002     # 0.2% of rows are duplicated

# Unusual but healthy days (used by experiments/evaluate.py): name -> (share of days, orders x, prices x)
SPECIAL_DAYS = {"festival": (0.03, 2.5, 1.0), "sale": (0.05, 1.6, 0.8), "slow": (0.05, 0.6, 1.0)}


def special_day(day, seed):
    """'festival', 'sale', 'slow' or 'ordinary'. Has its own random numbers, so the orders are not affected."""
    draw = np.random.default_rng([seed, day.toordinal(), 99]).random()
    for name in SPECIAL_DAYS:
        if draw < SPECIAL_DAYS[name][0]:
            return name
        draw -= SPECIAL_DAYS[name][0]
    return "ordinary"


def generate_products(num_products, seed):
    rng = np.random.default_rng(seed)
    categories = list(CATEGORIES.keys())
    rows = []
    for i in range(1, num_products + 1):
        category = categories[(i - 1) % len(categories)]
        low, high = CATEGORIES[category]
        list_price = round(float(rng.uniform(low, high)), 2)
        cost_price = round(list_price * float(rng.uniform(0.55, 0.80)), 2)
        rows.append({"product_id": f"P{i:03d}", "product_name": f"{category} Item {i}", "category": category,
                     "list_price_usd": list_price, "cost_price_usd": cost_price})
    return pd.DataFrame(rows)


def generate_orders_for_day(day, products, rates, seed, base_orders, special_days=False):
    """One day of orders. Random draws happen in a fixed order so the same day is always the same.
    special_days: also make some festival, sale and slow days."""
    rng = np.random.default_rng([seed, day.toordinal()])
    price_factor = 1.0
    if special_days:
        kind = special_day(day, seed)
        if kind != "ordinary":
            base_orders = base_orders * SPECIAL_DAYS[kind][1]
            price_factor = SPECIAL_DAYS[kind][2]
    if day.weekday() >= 5:
        n = int(rng.poisson(base_orders * 1.3))     # weekends are 30% busier
    else:
        n = int(rng.poisson(base_orders))

    product_idx = rng.integers(0, len(products), n)
    countries = rng.choice(COUNTRIES, n, p=COUNTRY_WEIGHTS)
    currencies = []
    exchange = []
    for c in countries:
        currencies.append(COUNTRY_CURRENCY[c])
        exchange.append(rates[COUNTRY_CURRENCY[c]])
    discount = rng.uniform(0.90, 1.05, n)
    unit_price = np.round(products["list_price_usd"].to_numpy()[product_idx] * np.array(exchange) * discount
                          * price_factor, 2)
    seconds = np.sort(rng.integers(0, 24 * 3600, n))
    customers = rng.integers(1, 5000, n)
    quantities = rng.choice([1, 1, 1, 2, 2, 3, 4, 5], n)
    payments = rng.choice(PAYMENT_METHODS, n).astype(object)
    statuses = rng.choice(STATUSES, n, p=STATUS_WEIGHTS)

    start = datetime.combine(day, datetime.min.time())
    order_ids = []
    customer_ids = []
    timestamps = []
    for i in range(n):
        order_ids.append(f"ORD-{day:%Y%m%d}-{i + 1:05d}")
        customer_ids.append(f"CUST-{customers[i]:05d}")
        timestamps.append((start + timedelta(seconds=int(seconds[i]))).isoformat())

    orders = pd.DataFrame({
        "order_id": order_ids,
        "customer_id": customer_ids,
        "product_id": products["product_id"].to_numpy()[product_idx],
        "quantity": quantities,
        "unit_price": unit_price,
        "currency": currencies,
        "order_timestamp": timestamps,
        "country": countries,
        "payment_method": payments,
        "status": statuses,
    })

    # a little real-world mess
    missing = rng.random(n) < MISSING_PAYMENT_RATE
    orders.loc[missing, "payment_method"] = None
    dupes = orders.sample(n=max(1, int(n * DUPLICATE_ROW_RATE)), random_state=int(rng.integers(1 << 31)))
    return pd.concat([orders, dupes]).sort_values("order_timestamp", kind="stable").reset_index(drop=True)


def write_products_db(products, db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    products.to_sql("products", conn, if_exists="replace", index=False)
    conn.commit()
    conn.close()


def generate(config, start, days):
    """Write the product database and `days` order files from `start`. Returns the file paths."""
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
                                         gen["base_orders_per_day"], gen.get("special_days", False))
        path = out_dir / f"orders_{day.isoformat()}.csv"
        orders.to_csv(path, index=False)
        written.append(path)
    return written
