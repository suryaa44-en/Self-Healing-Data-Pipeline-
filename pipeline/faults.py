"""Fault injection: turns a clean orders file into a realistically dirty one.

Each fault type is applied to a separate set of rows so the injected counts
are known exactly (ground truth for checking detection). Seeded, so the same
input always produces the same dirty file.
"""
from datetime import datetime

import numpy as np
import pandas as pd

MISSING_COLUMNS = {  # column -> share of injected missing values
    "payment_method": 0.25, "country": 0.20, "unit_price": 0.20, "quantity": 0.15,
    "customer_id": 0.10, "order_timestamp": 0.05, "product_id": 0.05,
}

FORMAT_BREAKERS = {
    "order_timestamp": lambda v: datetime.fromisoformat(v).strftime("%d/%m/%Y %H:%M"),
    "currency": lambda v: f" {v.lower()}$",
    "customer_id": lambda v: f"cust_{int(v[5:])}",
    "unit_price": lambda v: f"Rs.{float(v):,.2f}",
    "country": lambda v: v.lower(),
    "quantity": lambda v: f"{v} pcs",
}


def inject_faults(orders: pd.DataFrame, seed: int = 7, missing: int = 30, duplicates: int = 25,
                  invalid: int = 30, outliers: int = 12) -> pd.DataFrame:
    """orders must be read as strings (dtype=str). Returns a new dirty DataFrame."""
    rng = np.random.default_rng(seed)
    df = orders.copy().reset_index(drop=True)
    rows = rng.permutation(len(df))
    missing_rows, invalid_rows, outlier_rows = np.split(rows[:missing + invalid + outliers],
                                                        [missing, missing + invalid])

    cols = list(MISSING_COLUMNS)
    for row, col in zip(missing_rows, rng.choice(cols, missing, p=list(MISSING_COLUMNS.values()))):
        df.loc[row, col] = np.nan

    for row, col in zip(invalid_rows, rng.choice(list(FORMAT_BREAKERS), invalid)):
        df.loc[row, col] = FORMAT_BREAKERS[col](df.loc[row, col])

    for row in outlier_rows:
        if rng.random() < 0.5:
            df.loc[row, "quantity"] = str(int(rng.choice([50, 120, 999])))
        else:
            df.loc[row, "unit_price"] = f"{float(df.loc[row, 'unit_price']) * 100:.2f}"

    # Each duplicate lands right after its original, like a double-submitted order.
    dupes = df.loc[rng.choice(len(df), duplicates, replace=False)]
    return pd.concat([df, dupes]).sort_index(kind="stable").reset_index(drop=True)
