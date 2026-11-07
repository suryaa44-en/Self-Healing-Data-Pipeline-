"""Diagnosis: give each detected issue a likely cause, based on evidence.

The cause decides the repair. Example: a price exactly 100x the catalogue price is a
decimal-point mistake and can be corrected; an impossible quantity cannot be, so it
goes to human review.
"""
import math

import pandas as pd
from scipy.stats import chi2_contingency

MAR_PVALUE = 0.01
CONTEXT_COLUMNS = ["currency", "country", "status", "payment_method", "product_id"]

FORMAT_CAUSES = {
    "order_timestamp": "date written in a different format (e.g. DD/MM/YYYY)",
    "currency": "currency code in wrong case or with a symbol",
    "customer_id": "customer ID missing its standard prefix/padding",
    "product_id": "product ID missing its standard prefix/padding",
    "unit_price": "price written with a currency symbol or thousands separator",
    "quantity": "quantity written with a unit (e.g. '3 pcs')",
    "country": "country name in wrong case",
    "payment_method": "payment method in wrong case",
    "status": "status in wrong case",
    "order_id": "malformed order ID",
}


def missing_pattern(df, col, is_missing):
    """MCAR-like: missing values look random.
    MAR-like: missing values cluster in one group (chi-square test against other columns)."""
    count = int(is_missing.sum())
    if count < 3:
        return f"{count} missing in '{col}': too few to test; treated as random (MCAR-like)"

    best_column = None
    best_p = None
    for other in CONTEXT_COLUMNS:
        if other == col or other not in df:
            continue
        table = pd.crosstab(is_missing, df[other].fillna("<missing>"))
        if table.shape[0] < 2 or table.shape[1] < 2:
            continue
        p = chi2_contingency(table)[1]
        if best_p is None or p < best_p:
            best_column = other
            best_p = p

    if best_p is not None and best_p < MAR_PVALUE:
        return f"MAR-like: missing '{col}' values cluster by '{best_column}' (chi-square p={best_p:.1e})"
    return f"MCAR-like: missing '{col}' values look random (no link to other columns)"


def format_cause(col):
    return "Schema violation: " + FORMAT_CAUSES.get(col, "unexpected format")


def price_outlier_cause(ratio):
    """ratio = price / catalogue price. If it is close to 10, 100, 1000 ... the decimal point
    was shifted, and dividing by that number fixes it. Returns (factor or None, text)."""
    if not ratio or ratio <= 0 or math.isnan(ratio):
        return None, "Contextual anomaly: price unusable"
    power = round(math.log10(ratio))
    if power != 0 and abs(math.log10(ratio) - power) < 0.05:
        factor = 10.0 ** power
        return factor, f"Decimal-shift error: price is ~{factor:g}x the catalogue price"
    return None, f"Contextual anomaly: price is {ratio:.1f}x the catalogue price with no known cause"


def quantity_outlier_cause(value, fence):
    return f"Contextual anomaly: quantity {value:g} is far above the normal range (max {fence:g})"


def near_duplicate_cause(gap_seconds):
    return (f"High similarity: same customer, product, quantity and price {gap_seconds:.0f}s "
            f"after an earlier order")


def anomaly_cause(unusual):
    if not unusual:
        return "Batch profile differs from normal history"
    parts = []
    for name in unusual:
        parts.append(f"{name} (z={unusual[name]:+.1f})")
    return "Batch profile unusual: " + ", ".join(parts)


def drift_cause(row):
    text = f"Distribution of '{row['column']}' changed (PSI={row['psi']:.2f}"
    if row.get("ks_pvalue") is not None:
        text += f", KS p={row['ks_pvalue']:.1e}"
    return text + ")"
