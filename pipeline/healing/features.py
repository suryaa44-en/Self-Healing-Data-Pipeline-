"""Batch-level data-quality features: a few numbers that summarise one batch.

The anomaly detector learns what a normal batch looks like from these.
spark_features.py computes exactly the same numbers with PySpark.
"""
import pandas as pd

from pipeline.quality import is_missing, price_in_usd, is_valid_format
from pipeline.transformation import ORDER_COLUMNS

FEATURES = ["row_count", "null_rate", "dup_rate", "invalid_rate", "mean_price_usd",
            "mean_quantity", "distinct_customer_ratio", "completed_rate"]


def batch_features(df, rates):
    """df holds raw orders as text. A column missing from df counts as fully empty."""
    n = len(df)
    present = []
    for c in ORDER_COLUMNS:
        if c in df.columns:
            present.append(c)
    cells = n * len(ORDER_COLUMNS)

    nulls = n * (len(ORDER_COLUMNS) - len(present))
    invalid = 0
    for c in present:
        empty = is_missing(df[c])                       # True where the cell is empty
        nulls += int(empty.sum())
        invalid += int((~empty & ~is_valid_format(df[c], c)).sum())   # filled but wrongly written

    features = {"row_count": n, "null_rate": 0.0, "dup_rate": 0.0, "invalid_rate": 0.0, "mean_price_usd": 0.0,
                "mean_quantity": 0.0, "distinct_customer_ratio": 0.0, "completed_rate": 0.0}
    if cells:
        features["null_rate"] = round(nulls / cells, 6)
        features["invalid_rate"] = round(invalid / cells, 6)
    if n:
        features["dup_rate"] = round(int(df[present].duplicated().sum()) / n, 6)
        if "customer_id" in present:
            features["distinct_customer_ratio"] = round(df["customer_id"].nunique() / n, 6)
        if "status" in present:
            features["completed_rate"] = round(float((df["status"] == "completed").sum()) / n, 6)

    if "unit_price" in present and "currency" in present:
        price = price_in_usd(df, rates)
        if price.notna().any():
            features["mean_price_usd"] = round(float(price.mean()), 6)
    if "quantity" in present:
        qty = pd.to_numeric(df["quantity"].where(is_valid_format(df["quantity"], "quantity")), errors="coerce")
        if qty.notna().any():
            features["mean_quantity"] = round(float(qty.mean()), 6)
    return features
