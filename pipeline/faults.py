"""Fault injection: damage clean orders on purpose, so we can test the repairs.

Each kind of fault goes into different rows, so we know exactly what was broken
(the "truth" to check repairs against). Seeded: the same input always gives the
same damaged output.
"""
from datetime import datetime

import numpy as np
import pandas as pd

# column -> share of the injected missing values
MISSING_COLUMNS = {"payment_method": 0.25, "country": 0.20, "unit_price": 0.20, "quantity": 0.15,
                   "customer_id": 0.10, "order_timestamp": 0.05, "product_id": 0.05}

# columns we can write in a wrong format (the order matters for the random choices)
FORMAT_BREAK_COLUMNS = ["order_timestamp", "currency", "customer_id", "unit_price", "country", "quantity"]


def break_format(col, value):
    """Write a correct value the wrong way."""
    if col == "order_timestamp":
        return datetime.fromisoformat(value).strftime("%d/%m/%Y %H:%M")   # 2026-09-15T10:00 -> 15/09/2026 10:00
    if col == "currency":
        return " " + value.lower() + "$"                                   # INR -> " inr$"
    if col == "customer_id":
        return "cust_" + str(int(value[5:]))                               # CUST-00042 -> cust_42
    if col == "unit_price":
        return f"Rs.{float(value):,.2f}"                                   # 1234.5 -> Rs.1,234.50
    if col == "country":
        return value.lower()                                               # India -> india
    return value + " pcs"                                                  # 3 -> "3 pcs"


def add_label(labels, order_id, column, issue_type, cause, source=None):
    """Write one injected fault into the answer key (labels is None when nobody needs the key)."""
    if labels is not None:
        labels.append({"order_id": order_id, "column": column, "issue_type": issue_type, "cause": cause,
                       "source": source})


def inject_faults(orders, seed=7, missing=30, duplicates=25, invalid=30, outliers=12, labels=None):
    """orders must be read as text (dtype=str). Returns a new damaged table.
    labels: give an empty list to get the answer key (what was broken, and why)."""
    rng = np.random.default_rng(seed)
    df = orders.copy().reset_index(drop=True)

    # pick different rows for each kind of fault
    rows = rng.permutation(len(df))
    missing_rows = rows[:missing]
    invalid_rows = rows[missing:missing + invalid]
    outlier_rows = rows[missing + invalid:missing + invalid + outliers]

    # 1. empty some cells
    columns = list(MISSING_COLUMNS.keys())
    chosen = rng.choice(columns, missing, p=list(MISSING_COLUMNS.values()))
    for i in range(len(missing_rows)):
        df.loc[missing_rows[i], chosen[i]] = np.nan
        add_label(labels, df.loc[missing_rows[i], "order_id"], chosen[i], "Missing Value", "random")

    # 2. write some values in a wrong format
    chosen = rng.choice(FORMAT_BREAK_COLUMNS, invalid)
    for i in range(len(invalid_rows)):
        row = invalid_rows[i]
        col = chosen[i]
        df.loc[row, col] = break_format(col, df.loc[row, col])
        add_label(labels, df.loc[row, "order_id"], col, "Invalid Format", "format")

    # 3. extreme values: a huge quantity, or a price 100x too big
    for row in outlier_rows:
        if rng.random() < 0.5:
            df.loc[row, "quantity"] = str(int(rng.choice([50, 120, 999])))
            add_label(labels, df.loc[row, "order_id"], "quantity", "Outlier", "quantity")
        else:
            df.loc[row, "unit_price"] = f"{float(df.loc[row, 'unit_price']) * 100:.2f}"
            add_label(labels, df.loc[row, "order_id"], "unit_price", "Outlier", "decimal_shift")

    # 4. duplicates: each copy lands right after its original, like a double-submitted order
    dupes = df.loc[rng.choice(len(df), duplicates, replace=False)]
    for order_id in dupes["order_id"]:
        add_label(labels, order_id, "(entire row)", "Duplicate Record", "exact_copy")
    return pd.concat([df, dupes]).sort_index(kind="stable").reset_index(drop=True)


# ---- Phase 2 scenarios ---------------------------------------------------------------------
# Each scenario takes a clean day (as text) and returns (damaged, truth). The truth is what a
# perfect repair would give. For real changes at the source (price rise, lost orders) the
# truth is the changed data itself, because there is nothing to "fix".

def inject_near_duplicates(df, n, rng, labels=None, gap=(5, 90)):
    """Re-submitted orders: same customer/product/quantity/price, a new order ID, a few seconds later.
    gap: shortest and longest wait in seconds."""
    df = df.reset_index(drop=True)
    # only copy rows whose date is still readable (other faults may have damaged some)
    readable = df["order_timestamp"].astype("string").str.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
    picks = rng.choice(df.index[readable.fillna(False).astype(bool)], n, replace=False)
    last_number = int(df["order_id"].str[-5:].astype(int).max())
    copies = df.loc[picks].copy()
    number = 0
    for idx in copies.index:
        number += 1
        later = datetime.fromisoformat(copies.at[idx, "order_timestamp"]) + pd.Timedelta(
            seconds=int(rng.integers(*gap)))
        copies.at[idx, "order_timestamp"] = later.isoformat()
        copies.at[idx, "order_id"] = copies.at[idx, "order_id"][:13] + f"{last_number + number:05d}"
        add_label(labels, copies.at[idx, "order_id"], "(entire row)", "Near Duplicate", "resubmitted")
    return pd.concat([df, copies]).sort_index(kind="stable").reset_index(drop=True)


RENAMES = {"unit_price": "price", "quantity": "qty", "customer_id": "client_ref"}


def label_renames(labels):
    for column in RENAMES:
        add_label(labels, "*", column, "Schema Drift", "renamed", RENAMES[column])


def scenario_mixed_quality(clean, rng, labels=None):
    dirty = inject_faults(clean, seed=int(rng.integers(1 << 31)), labels=labels)
    return inject_near_duplicates(dirty, 8, rng, labels), clean


def scenario_schema_drift(clean, rng, labels=None):
    label_renames(labels)
    dirty = clean.rename(columns=RENAMES)
    dirty.insert(3, "coupon_code", rng.choice(["", "SAVE10", "FEST20"], len(dirty)))
    return dirty, clean


def scenario_outliers(clean, rng, labels=None):
    dirty = inject_faults(clean, seed=int(rng.integers(1 << 31)), missing=0, duplicates=0, invalid=0, outliers=30,
                          labels=labels)
    return dirty, clean


def scenario_price_drift(clean, rng, labels=None, factor=1.35):
    drifted = clean.copy()
    drifted["unit_price"] = (drifted["unit_price"].astype(float) * factor).round(2).astype(str)
    return drifted, drifted


def scenario_volume_drop(clean, rng, labels=None, keep=0.4):
    kept = clean.sample(frac=keep, random_state=int(rng.integers(1 << 31))).sort_index()
    return kept, kept


def scenario_combined(clean, rng, labels=None):
    dirty, _ = scenario_mixed_quality(clean, rng, labels)
    label_renames(labels)
    return dirty.rename(columns=RENAMES), clean


def scenario_subtle(clean, rng, labels=None, each=10):
    """Errors that look like normal values, so the rules are not made for them. Shows AutoHeal's limits."""
    dirty = clean.copy()
    rows = rng.permutation(len(dirty))[:3 * each]
    for i in range(len(rows)):
        row = rows[i]
        issue = "Subtle: wrong value"
        if i < each:                                    # price doubled (the rule starts at 3x)
            col = "unit_price"
            dirty.loc[row, col] = f"{float(dirty.loc[row, col]) * 2:.2f}"
        elif i < 2 * each:                              # quantity 3 too high, still a normal order size
            col = "quantity"
            dirty.loc[row, col] = str(int(float(dirty.loc[row, col])) + 3)
        else:                                           # another valid country (no longer fits the currency)
            col = "country"
            issue = "Country Mismatch"
            others = []
            for name in ["India", "USA", "UK", "Germany"]:
                if name != dirty.loc[row, col]:
                    others.append(name)
            dirty.loc[row, col] = str(rng.choice(others))
        add_label(labels, dirty.loc[row, "order_id"], col, issue, "subtle")
    # sent again 3 to 10 minutes later (the near-duplicate window is 2 minutes)
    late = []
    dirty = inject_near_duplicates(dirty, each, rng, late, gap=(180, 600))
    for label in late:
        add_label(labels, label["order_id"], label["column"], "Subtle: late duplicate", "subtle")
    return dirty, clean


SCENARIOS = {
    "mixed_quality": ("Missing values, duplicates, near-duplicates, bad formats, outliers", scenario_mixed_quality),
    "schema_drift": ("Source renamed 3 columns and added a new one", scenario_schema_drift),
    "outliers": ("Decimal-shifted prices and impossible quantities", scenario_outliers),
    "price_drift": ("All prices rose 35% at the source (real change, not an error)", scenario_price_drift),
    "volume_drop": ("60% of the day's orders never arrived", scenario_volume_drop),
    "combined": ("Data-quality faults plus the same column renames as before", scenario_combined),
}

# only used by experiments/evaluate.py, and reported separately
HARD_SCENARIOS = {
    "subtle": ("Wrong values that look normal, and duplicates sent minutes later", scenario_subtle),
}
