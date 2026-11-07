"""Data-quality detection and automatic repair (Review 1 prototype).

detect_issues() finds four issue types: missing values, duplicate records,
invalid formats and outliers. repair() fixes them in a fixed order and logs
how many records each action fixed. Rows that cannot be repaired safely
(missing order_id / product_id) are quarantined instead of guessed.
The full self-healing engine (Phases 3-5) builds on this module.
"""
import re
from datetime import datetime

import numpy as np
import pandas as pd

from .datagen import COUNTRIES, COUNTRY_CURRENCY, PAYMENT_METHODS, STATUSES
from .transformation import ORDER_COLUMNS

CURRENCIES = sorted(set(COUNTRY_CURRENCY.values()))
FORMATS = {
    "order_id": r"ORD-\d{8}-\d{5}",
    "customer_id": r"CUST-\d{5}",
    "product_id": r"P\d{3}",
    "quantity": r"\d+",
    "unit_price": r"\d+(\.\d+)?",
    "currency": "|".join(CURRENCIES),
    "order_timestamp": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
    "country": "|".join(COUNTRIES),
    "payment_method": "|".join(PAYMENT_METHODS + ["unknown"]),  # "unknown" = explicitly unrecorded
    "status": "|".join(STATUSES),
}
UNREPAIRABLE = ["order_id", "product_id"]
UNKNOWN_CUSTOMER = "CUST-00000"
PRICE_RATIO_LIMIT = 3.0   # price outlier: > 3x or < 1/3 of the product's list price
QUANTITY_IQR_K = 3.0      # quantity outlier: above Q3 + 3*IQR

MISSING, DUPLICATE, INVALID, OUTLIER = "Missing Value", "Duplicate Record", "Invalid Format", "Outlier"


def _missing(s: pd.Series) -> pd.Series:
    return s.isna() | (s.astype("string").str.strip() == "")


def _valid_format(s: pd.Series, col: str) -> pd.Series:
    return s.astype("string").str.fullmatch(FORMATS[col]).fillna(False).astype(bool)


def _price_usd(df: pd.DataFrame, rates: dict) -> pd.Series:
    price = pd.to_numeric(df["unit_price"].where(_valid_format(df["unit_price"], "unit_price")), errors="coerce")
    return price / df["currency"].map(rates).astype(float)


def _quantity_fence(qty: pd.Series) -> float:
    q1, q3 = qty.quantile([0.25, 0.75])
    return q3 + QUANTITY_IQR_K * (q3 - q1)


def _outlier_masks(df, list_prices, rates):
    qty = pd.to_numeric(df["quantity"].where(_valid_format(df["quantity"], "quantity")), errors="coerce")
    ratio = _price_usd(df, rates) / df["product_id"].map(list_prices)
    price_out = (ratio > PRICE_RATIO_LIMIT) | (ratio < 1 / PRICE_RATIO_LIMIT)
    return qty > _quantity_fence(qty.dropna()), price_out.fillna(False)


def detect_issues(df: pd.DataFrame, list_prices: pd.Series, rates: dict) -> pd.DataFrame:
    """One row per issue: row (1-based), column, issue_type, original_value."""
    found = []

    def add(mask, col, issue):
        for idx in df.index[mask]:
            found.append({"row": int(idx) + 1, "column": col, "issue_type": issue,
                          "original_value": None if col == "(entire row)" else df.at[idx, col]})

    for col in ORDER_COLUMNS:
        miss = _missing(df[col])
        add(miss, col, MISSING)
        add(~miss & ~_valid_format(df[col], col), col, INVALID)
    add(df.duplicated(keep="first"), "(entire row)", DUPLICATE)
    qty_out, price_out = _outlier_masks(df, list_prices, rates)
    add(qty_out, "quantity", OUTLIER)
    add(price_out, "unit_price", OUTLIER)
    issues = pd.DataFrame(found, columns=["row", "column", "issue_type", "original_value"])
    return issues.sort_values(["row", "column"], ignore_index=True)


def quality_score(df: pd.DataFrame, issues: pd.DataFrame) -> float:
    """Share of rows with no issue at all, in percent."""
    return 100.0 * (1 - issues["row"].nunique() / len(df)) if len(df) else 100.0


# ---- repair -----------------------------------------------------------------

COUNTRY_NAMES = {c.lower(): c for c in COUNTRIES}
CURRENCY_COUNTRY = {"INR": "India", "USD": "USA", "GBP": "UK"}  # EUR is ambiguous


def _fix_format(col: str, value) -> str | None:
    v = str(value).strip()
    fixed = None
    if col == "currency":
        fixed = re.sub("[^A-Za-z]", "", v).upper()
    elif col == "country":
        fixed = COUNTRY_NAMES.get(v.lower())
    elif col in ("payment_method", "status"):
        fixed = v.lower()
    elif col in ("customer_id", "product_id", "quantity"):
        m = re.search(r"\d+", v)
        if m:
            n = int(m.group())
            if col == "customer_id":
                fixed = f"CUST-{n:05d}"
            elif col == "product_id":
                fixed = f"P{n:03d}"
            else:
                fixed = str(n)
    elif col == "unit_price":
        m = re.search(r"\d[\d,]*(\.\d+)?", v)
        fixed = m.group().replace(",", "") if m else None
    elif col == "order_timestamp":
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                fixed = datetime.strptime(v, fmt).isoformat()
                break
            except ValueError:
                continue
    return fixed if fixed is not None and re.fullmatch(FORMATS[col], fixed) else None


def _mode(s: pd.Series):
    return s.dropna().mode().iloc[0]


def repair(df: pd.DataFrame, list_prices: pd.Series, rates: dict):
    """Returns (repaired_df, quarantined_df, actions). actions: [{issue, action, records_fixed}]."""
    df = df.copy()
    actions = []

    # 1. duplicates
    before = len(df)
    df = df.drop_duplicates(keep="first")
    actions.append({"issue": DUPLICATE, "action": "Removed duplicate rows", "records_fixed": before - len(df)})

    # 2. invalid formats: fix where the intended value is clear, otherwise blank it for imputation
    fixed = blanked = 0
    for col in ORDER_COLUMNS:
        bad = ~_missing(df[col]) & ~_valid_format(df[col], col)
        for idx in df.index[bad]:
            value = _fix_format(col, df.at[idx, col])
            df.at[idx, col] = value if value is not None else np.nan
            fixed += value is not None
            blanked += value is None
    actions.append({"issue": INVALID, "action": "Corrected format (dates, currency codes, IDs, numbers)",
                    "records_fixed": fixed})

    # 3. outliers (before imputation, so medians come from trustworthy values)
    qty_out, price_out = _outlier_masks(df, list_prices, rates)
    qty = pd.to_numeric(df["quantity"], errors="coerce")
    fence = int(_quantity_fence(qty[~qty_out].dropna()))
    df.loc[qty_out, "quantity"] = str(fence)
    df.loc[price_out, "unit_price"] = np.nan  # re-filled below from the product's median price
    actions.append({"issue": OUTLIER, "action": f"Capped quantity to valid range (max {fence}); "
                                                f"reset extreme prices to product median",
                    "records_fixed": int(qty_out.sum() + price_out.sum())})

    # 4. missing values
    filled = 0
    quarantine_mask = df[UNREPAIRABLE].apply(_missing).any(axis=1)
    quarantined = df[quarantine_mask].copy()
    df = df[~quarantine_mask].copy()

    def fill(col, values):
        nonlocal filled
        miss = _missing(df[col])
        df.loc[miss, col] = values[miss] if isinstance(values, pd.Series) else values
        filled += int(miss.sum())

    # Country and currency imply each other; EUR maps to the most common EUR country.
    fill("currency", df["country"].map(COUNTRY_CURRENCY))
    country_guess = df["currency"].map(CURRENCY_COUNTRY)
    country_guess[df["currency"] == "EUR"] = _mode(df.loc[df["currency"] == "EUR", "country"])
    fill("country", country_guess.fillna(_mode(df["country"])))
    fill("currency", df["country"].map(COUNTRY_CURRENCY))
    fill("quantity", str(_mode(df["quantity"])))
    price = pd.to_numeric(df["unit_price"], errors="coerce")
    median = price.groupby([df["product_id"], df["currency"]]).transform("median")
    fallback = (df["product_id"].map(list_prices) * df["currency"].map(rates)).round(2)
    fill("unit_price", median.fillna(fallback).round(2).astype(str))
    fill("order_timestamp", df["order_timestamp"].ffill().bfill())
    fill("customer_id", UNKNOWN_CUSTOMER)
    fill("payment_method", _mode(df["payment_method"]))
    fill("status", _mode(df["status"]))
    # Cells blanked by steps 2-3 were refilled here but are already counted under those issues.
    actions.append({"issue": MISSING, "action": "Filled with mode / product median / previous timestamp",
                    "records_fixed": filled - blanked - int(price_out.sum())})
    actions.append({"issue": "Unrepairable", "action": "Quarantined rows missing order_id or product_id",
                    "records_fixed": len(quarantined)})
    return df.reset_index(drop=True), quarantined, actions
