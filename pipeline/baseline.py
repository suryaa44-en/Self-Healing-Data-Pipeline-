"""Normal rule-based cleaning: what AutoHeal is compared against.

These are the usual fixed rules found in hand-written cleaning scripts:
  * stop if an expected column is missing (it cannot handle renamed columns)
  * remove exact duplicate rows
  * turn numbers and dates into numbers and dates; anything unreadable becomes empty
  * fill empty numbers with the column average, empty text with the most common value
  * clip extreme numbers to the IQR limits (Q1 - 1.5*IQR, Q3 + 1.5*IQR)
  * drop rows without an order ID or time
No confidence score, no double-check, no human review.
"""
import pandas as pd

from pipeline.exceptions import SchemaValidationError
from pipeline.transformation import ORDER_COLUMNS

NUMERIC = ["quantity", "unit_price"]
TEXT = ["customer_id", "product_id", "currency", "country", "payment_method", "status"]


def rule_based_clean(raw):
    missing = []
    for c in ORDER_COLUMNS:
        if c not in raw.columns:
            missing.append(c)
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
        q1 = df[col].quantile(0.25)
        q3 = df[col].quantile(0.75)
        df[col] = df[col].clip(q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1))
    df["quantity"] = df["quantity"].round().astype(int)
    df["unit_price"] = df["unit_price"].round(2)
    for col in TEXT:
        df[col] = df[col].fillna(df[col].mode().iloc[0])
    return df.reset_index(drop=True)
