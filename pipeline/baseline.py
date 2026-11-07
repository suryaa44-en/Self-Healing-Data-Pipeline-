"""Conventional rule-based cleaning: the baseline AutoHeal is compared against (Objective 6).

Typical fixed rules found in hand-written ETL scripts:
  * reject the batch if expected columns are missing (no schema adaptation)
  * drop exact duplicate rows
  * coerce numbers and dates; anything unparseable becomes missing
  * fill missing numbers with the column mean, missing text with the column mode
  * clip numeric outliers to the IQR fences (Q1 - 1.5*IQR, Q3 + 1.5*IQR)
  * drop rows without an order_id or timestamp
No confidence, no verification, no human review.
"""
import pandas as pd

from pipeline.exceptions import SchemaValidationError
from pipeline.transformation import ORDER_COLUMNS

NUMERIC = ["quantity", "unit_price"]


def rule_based_clean(raw: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in ORDER_COLUMNS if c not in raw.columns]
    if missing:
        raise SchemaValidationError(f"Baseline cannot process batch: missing columns {missing}", missing)
    df = raw[ORDER_COLUMNS].drop_duplicates().copy()
    for col in ORDER_COLUMNS:
        df[col] = df[col].astype("string").str.strip()
    for col in NUMERIC:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df["order_timestamp"] = pd.to_datetime(df["order_timestamp"], format="%Y-%m-%dT%H:%M:%S", errors="coerce")
    df = df.dropna(subset=["order_id", "order_timestamp"])

    for col in NUMERIC:
        df[col] = df[col].fillna(df[col].mean())
        q1, q3 = df[col].quantile([0.25, 0.75])
        df[col] = df[col].clip(q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1))
    df["quantity"] = df["quantity"].round().astype(int)
    df["unit_price"] = df["unit_price"].round(2)
    for col in ["customer_id", "product_id", "currency", "country", "payment_method", "status"]:
        df[col] = df[col].fillna(df[col].mode().iloc[0])
    return df.reset_index(drop=True)
