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


# ---- Phase 2 scenarios --------------------------------------------------------------
# Each scenario takes a clean day (strings) and returns (dirty, truth). truth is what a
# perfect repair would produce; for genuine source changes (drift, lost rows) it is the
# changed data itself, because there is nothing to "fix".

def inject_near_duplicates(df: pd.DataFrame, n: int, rng) -> pd.DataFrame:
    """Re-submitted orders: same customer/product/qty/price, new order_id, a few seconds later."""
    df = df.reset_index(drop=True)
    # only copy rows whose date is still readable (other faults may have damaged some)
    readable = df["order_timestamp"].astype("string").str.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
    picks = rng.choice(df.index[readable.fillna(False).astype(bool)], n, replace=False)
    last = int(df["order_id"].str[-5:].astype(int).max())
    copies = df.loc[picks].copy()
    for i, (idx, row) in enumerate(copies.iterrows(), start=1):
        ts = datetime.fromisoformat(row["order_timestamp"]) + pd.Timedelta(seconds=int(rng.integers(5, 90)))
        copies.at[idx, "order_timestamp"] = ts.isoformat()
        copies.at[idx, "order_id"] = f"{row['order_id'][:13]}{last + i:05d}"
    return pd.concat([df, copies]).sort_index(kind="stable").reset_index(drop=True)


def scenario_mixed_quality(clean, rng):
    dirty = inject_faults(clean, seed=int(rng.integers(1 << 31)))
    return inject_near_duplicates(dirty, 8, rng), clean


def scenario_schema_drift(clean, rng):
    dirty = clean.rename(columns={"unit_price": "price", "quantity": "qty", "customer_id": "client_ref"})
    dirty.insert(3, "coupon_code", rng.choice(["", "SAVE10", "FEST20"], len(dirty)))
    return dirty, clean


def scenario_outliers(clean, rng):
    return inject_faults(clean, seed=int(rng.integers(1 << 31)), missing=0, duplicates=0, invalid=0,
                         outliers=30), clean


def scenario_price_drift(clean, rng, factor: float = 1.35):
    drifted = clean.copy()
    drifted["unit_price"] = (drifted["unit_price"].astype(float) * factor).round(2).astype(str)
    return drifted, drifted


def scenario_volume_drop(clean, rng, keep: float = 0.4):
    kept = clean.sample(frac=keep, random_state=int(rng.integers(1 << 31))).sort_index()
    return kept, kept


def scenario_combined(clean, rng):
    dirty, _ = scenario_mixed_quality(clean, rng)
    return dirty.rename(columns={"unit_price": "price", "quantity": "qty", "customer_id": "client_ref"}), clean


SCENARIOS = {
    "mixed_quality": ("Missing values, duplicates, near-duplicates, bad formats, outliers", scenario_mixed_quality),
    "schema_drift": ("Source renamed 3 columns and added a new one", scenario_schema_drift),
    "outliers": ("Decimal-shifted prices and impossible quantities", scenario_outliers),
    "price_drift": ("All prices rose 35% at the source (real change, not an error)", scenario_price_drift),
    "volume_drop": ("60% of the day's orders never arrived", scenario_volume_drop),
    "combined": ("Data-quality faults plus the same column renames as before", scenario_combined),
}
