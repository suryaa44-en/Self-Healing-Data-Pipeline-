"""Data-quality rules: what a correct value looks like, how to find problems, and
the simple repair used in the Review 1 prototype.

detect_issues() finds 4 kinds of problems: missing values, duplicate rows,
wrongly written values (invalid format) and extreme values (outliers).
The Phase 2 engine (pipeline/healing) uses these same rules.
"""
import re
from datetime import datetime

import numpy as np
import pandas as pd

from pipeline.datagen import COUNTRIES, COUNTRY_CURRENCY, PAYMENT_METHODS, STATUSES
from pipeline.transformation import ORDER_COLUMNS

CURRENCIES = sorted(set(COUNTRY_CURRENCY.values()))

# What a correct value looks like, for each column (a "regular expression" pattern).
# Example: order_id must look like ORD-20260915-00001
FORMATS = {
    "order_id": r"ORD-\d{8}-\d{5}",
    "customer_id": r"CUST-\d{5}",
    "product_id": r"P\d{3,4}",                            # P001 ... P9999
    "quantity": r"\d+",                                   # whole number
    "unit_price": r"\d+(\.\d+)?",                         # number, maybe with decimals
    "currency": "|".join(CURRENCIES),                     # one of USD / INR / EUR / GBP
    "order_timestamp": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",   # 2026-09-15T10:30:00
    "country": "|".join(COUNTRIES),
    "payment_method": "|".join(PAYMENT_METHODS + ["unknown"]),  # "unknown" = not recorded
    "status": "|".join(STATUSES),
}
UNREPAIRABLE = ["order_id", "product_id"]   # if these are missing we cannot guess them
UNKNOWN_CUSTOMER = "CUST-00000"
PRICE_RATIO_LIMIT = 3.0   # a price more than 3x (or less than 1/3) the catalogue price is an outlier
QUANTITY_IQR_K = 1.5      # a quantity above Q3 + 1.5 * IQR (on a log scale) is an outlier (Tukey's rule)

MISSING = "Missing Value"
DUPLICATE = "Duplicate Record"
INVALID = "Invalid Format"
OUTLIER = "Outlier"


# ---- basic checks -----------------------------------------------------------------------

def is_missing(s):
    """True where the cell is empty (nothing, or only spaces)."""
    return s.isna() | (s.astype("string").str.strip() == "")


def is_valid_format(s, col):
    """True where the value matches the correct pattern for that column."""
    return s.astype("string").str.fullmatch(FORMATS[col]).fillna(False).astype(bool)


def price_in_usd(df, rates):
    """Each order's price converted to US dollars (rates are 1 USD = x)."""
    valid_prices = df["unit_price"].where(is_valid_format(df["unit_price"], "unit_price"))
    price = pd.to_numeric(valid_prices, errors="coerce")
    return price / df["currency"].map(rates).astype(float)


def quantity_limit(qty):
    """Highest normal quantity. Order sizes grow by multiplying (1, 6, 12, 24, 48 ...), so the
    spread is measured on a log scale: limit = exp(Q3 + 1.5 * IQR) of log(quantity)."""
    logs = np.log(qty[qty > 0])
    q1 = logs.quantile(0.25)
    q3 = logs.quantile(0.75)
    return float(np.exp(q3 + QUANTITY_IQR_K * (q3 - q1)))


def find_outliers(df, list_prices, rates, qty_limit=None):
    """Returns two True/False columns: quantity too big, price far from the catalogue price.
    qty_limit: use this limit instead of working it out from df (so a re-check uses the same limit)."""
    valid_qty = df["quantity"].where(is_valid_format(df["quantity"], "quantity"))
    qty = pd.to_numeric(valid_qty, errors="coerce")
    if qty_limit is None:
        qty_limit = quantity_limit(qty.dropna())
    qty_out = qty > qty_limit

    ratio = price_in_usd(df, rates) / df["product_id"].map(list_prices)   # 1.0 = exactly catalogue price
    price_out = (ratio > PRICE_RATIO_LIMIT) | (ratio < 1 / PRICE_RATIO_LIMIT)
    return qty_out, price_out.fillna(False)


# ---- find all problems ------------------------------------------------------------------

def add_issues(found, df, mask, col, issue):
    """Add one entry to `found` for each row where mask is True."""
    for idx in df.index[mask]:
        if col == "(entire row)":
            value = None
        else:
            value = df.at[idx, col]
        found.append({"row": int(idx) + 1, "column": col, "issue_type": issue, "original_value": value})


def detect_issues(df, list_prices, rates, qty_limit=None):
    """A table with one row per problem: row number, column, issue type, original value."""
    found = []
    for col in ORDER_COLUMNS:
        empty = is_missing(df[col])
        add_issues(found, df, empty, col, MISSING)
        add_issues(found, df, ~empty & ~is_valid_format(df[col], col), col, INVALID)
    add_issues(found, df, df.duplicated(keep="first"), "(entire row)", DUPLICATE)
    qty_out, price_out = find_outliers(df, list_prices, rates, qty_limit)
    add_issues(found, df, qty_out, "quantity", OUTLIER)
    add_issues(found, df, price_out, "unit_price", OUTLIER)
    issues = pd.DataFrame(found, columns=["row", "column", "issue_type", "original_value"])
    return issues.sort_values(["row", "column"], ignore_index=True)


def quality_score(df, issues):
    """Percentage of rows that have no problem at all."""
    if len(df) == 0:
        return 100.0
    bad_rows = issues["row"].nunique()
    return 100.0 * (1 - bad_rows / len(df))


# ---- fixing wrongly written values ------------------------------------------------------

COUNTRY_NAMES = {}
for country in COUNTRIES:
    COUNTRY_NAMES[country.lower()] = country          # "india" -> "India"
CURRENCY_COUNTRY = {"INR": "India", "USD": "USA", "GBP": "UK"}  # EUR could be France or Germany


def fix_format(col, value):
    """Rewrite a badly written value in the correct format. Returns None if not possible."""
    v = str(value).strip()
    fixed = None
    # a negative quantity or price is not a writing mistake (e.g. a stock adjustment), so don't "fix" it
    if (col == "quantity" or col == "unit_price") and v.startswith("-"):
        return None
    if col == "currency":
        fixed = re.sub("[^A-Za-z]", "", v).upper()            # " inr$" -> "INR"
    elif col == "country":
        fixed = COUNTRY_NAMES.get(v.lower())                   # "india" -> "India"
    elif col == "payment_method" or col == "status":
        fixed = v.lower()                                      # "UPI" -> "upi"
    elif col == "customer_id" or col == "product_id" or col == "quantity":
        m = re.search(r"\d+", v)                               # take the number out
        if m:
            n = int(m.group())
            if col == "customer_id":
                fixed = f"CUST-{n:05d}"                        # "cust_42" -> "CUST-00042"
            elif col == "product_id":
                fixed = f"P{n:03d}"                            # "p5" -> "P005"
            else:
                fixed = str(n)                                 # "3 pcs" -> "3"
    elif col == "unit_price":
        m = re.search(r"\d[\d,]*(\.\d+)?", v)                  # "Rs.1,234.50" -> "1234.50"
        if m:
            fixed = m.group().replace(",", "")
    elif col == "order_timestamp":
        for fmt in ["%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"]:
            try:
                fixed = datetime.strptime(v, fmt).isoformat()
                break
            except ValueError:
                continue

    # only accept the fix if it now matches the correct pattern
    if fixed is not None and re.fullmatch(FORMATS[col], fixed):
        return fixed
    return None


def most_common(s):
    """The value that appears most often (ignoring empty cells)."""
    return s.dropna().mode().iloc[0]


# ---- Review 1 prototype repair (Phase 2 uses pipeline/healing/engine.py instead) ----------

def fill_empty_cells(df, col, values):
    """Fill empty cells of df[col] with `values` (one value, or one per row). Returns how many were filled."""
    empty = is_missing(df[col])
    if isinstance(values, pd.Series):
        df.loc[empty, col] = values[empty]
    else:
        df.loc[empty, col] = values
    return int(empty.sum())


def repair(df, list_prices, rates):
    """Simple fix-everything repair from Review 1.
    Returns (repaired rows, quarantined rows, list of actions with how many records were fixed)."""
    df = df.copy()
    actions = []

    # 1. remove duplicate rows
    before = len(df)
    df = df.drop_duplicates(keep="first")
    actions.append({"issue": DUPLICATE, "action": "Removed duplicate rows", "records_fixed": before - len(df)})

    # 2. fix wrongly written values; if a value can't be fixed, empty it (step 4 fills it)
    fixed = 0
    blanked = 0
    for col in ORDER_COLUMNS:
        bad = ~is_missing(df[col]) & ~is_valid_format(df[col], col)
        for idx in df.index[bad]:
            value = fix_format(col, df.at[idx, col])
            if value is None:
                df.at[idx, col] = np.nan
                blanked += 1
            else:
                df.at[idx, col] = value
                fixed += 1
    actions.append({"issue": INVALID, "action": "Corrected format (dates, currency codes, IDs, numbers)",
                    "records_fixed": fixed})

    # 3. outliers: cap big quantities; empty extreme prices (step 4 fills them with the product's usual price)
    qty_out, price_out = find_outliers(df, list_prices, rates)
    qty = pd.to_numeric(df["quantity"], errors="coerce")
    limit = int(quantity_limit(qty[~qty_out].dropna()))
    df.loc[qty_out, "quantity"] = str(limit)
    df.loc[price_out, "unit_price"] = np.nan
    actions.append({"issue": OUTLIER, "action": f"Capped quantity to valid range (max {limit}); "
                                                f"reset extreme prices to product median",
                    "records_fixed": int(qty_out.sum() + price_out.sum())})

    # 4. missing values. Rows without order_id or product_id are set aside (quarantined).
    no_id = df[UNREPAIRABLE].apply(is_missing).any(axis=1)
    quarantined = df[no_id].copy()
    df = df[~no_id].copy()

    filled = 0
    # country and currency tell us each other; EUR -> the most common EUR country
    filled += fill_empty_cells(df, "currency", df["country"].map(COUNTRY_CURRENCY))
    country_guess = df["currency"].map(CURRENCY_COUNTRY)
    country_guess[df["currency"] == "EUR"] = most_common(df.loc[df["currency"] == "EUR", "country"])
    filled += fill_empty_cells(df, "country", country_guess.fillna(most_common(df["country"])))
    filled += fill_empty_cells(df, "currency", df["country"].map(COUNTRY_CURRENCY))
    filled += fill_empty_cells(df, "quantity", str(most_common(df["quantity"])))
    # price: usual price of that product in that currency, else catalogue price x rate
    price = pd.to_numeric(df["unit_price"], errors="coerce")
    median = price.groupby([df["product_id"], df["currency"]]).transform("median")
    fallback = (df["product_id"].map(list_prices) * df["currency"].map(rates)).round(2)
    filled += fill_empty_cells(df, "unit_price", median.fillna(fallback).round(2).astype(str))
    filled += fill_empty_cells(df, "order_timestamp", df["order_timestamp"].ffill().bfill())
    filled += fill_empty_cells(df, "customer_id", UNKNOWN_CUSTOMER)
    filled += fill_empty_cells(df, "payment_method", most_common(df["payment_method"]))
    filled += fill_empty_cells(df, "status", most_common(df["status"]))

    # cells emptied in steps 2-3 were counted there already, so don't count them twice
    actions.append({"issue": MISSING, "action": "Filled with mode / product median / previous timestamp",
                    "records_fixed": filled - blanked - int(price_out.sum())})
    actions.append({"issue": "Unrepairable", "action": "Quarantined rows missing order_id or product_id",
                    "records_fixed": len(quarantined)})
    return df.reset_index(drop=True), quarantined, actions
