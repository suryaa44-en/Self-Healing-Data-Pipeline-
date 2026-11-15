"""Score a cleaned batch against the truth (the clean data before it was damaged on purpose).

Each output cell is one of:
  * correct  - matches the truth: price within 10%, quantity exact, time within 10 minutes,
               text exact. A value missing in the truth that is also left empty/'unknown' is correct.
  * unknown  - the output says empty/'unknown' but the truth had a value: the information was
               lost, but nothing false was written
  * wrong    - the output holds a different value than the truth (a wrong repair)
"""
import pandas as pd

from pipeline.transformation import ORDER_COLUMNS

COMPARE = ["customer_id", "product_id", "quantity", "unit_price", "currency", "order_timestamp", "country",
           "payment_method", "status"]   # every column except order_id (used to match rows)
UNKNOWN = ["unknown", "CUST-00000"]


def normalise(df):
    """Same format for both tables: numbers as numbers, times as times, one row per order ID."""
    out = df[ORDER_COLUMNS].copy()
    for col in ORDER_COLUMNS:
        out[col] = out[col].astype("string").str.strip()
    out["quantity"] = pd.to_numeric(out["quantity"], errors="coerce")
    out["unit_price"] = pd.to_numeric(out["unit_price"], errors="coerce")
    out["order_timestamp"] = pd.to_datetime(out["order_timestamp"], errors="coerce", format="mixed")
    return out.drop_duplicates("order_id").set_index("order_id")


def is_unknown(got):
    return got.isna() | got.astype("string").isin(UNKNOWN).fillna(False).astype(bool)


def cell_correct(col, got, true):
    """True/False per row: is the output value correct?"""
    if col == "unit_price":
        match = (got - true).abs() <= 0.10 * true
    elif col == "quantity":
        match = got == true
    elif col == "order_timestamp":
        match = (got - true).abs() <= pd.Timedelta(minutes=10)
    else:
        match = got == true
    both_empty = true.isna() & is_unknown(got)
    return both_empty | match.fillna(False).astype(bool)


def score_against_truth(output, truth):
    truth_n = normalise(truth)
    if output is None:      # the method failed the whole batch
        return {"rows_out": 0, "rows_retained_pct": 0.0, "spurious_rows": 0, "cell_accuracy_pct": None,
                "unknown_cells": None, "wrong_cells": None}

    out_n = normalise(output)
    common = out_n.index.intersection(truth_n.index)      # orders in both tables
    correct = 0
    unknown = 0
    total = 0
    for col in COMPARE:
        got = out_n.loc[common, col]
        true = truth_n.loc[common, col]
        ok = cell_correct(col, got, true)
        correct += int(ok.sum())
        unknown += int((~ok & is_unknown(got)).sum())
        total += len(ok)

    accuracy = None
    if total:
        accuracy = round(100 * correct / total, 2)
    return {
        "rows_out": len(out_n),
        "rows_retained_pct": round(100 * len(common) / len(truth_n), 2),
        "spurious_rows": int(len(out_n.index.difference(truth_n.index))),   # e.g. duplicates left in
        "cell_accuracy_pct": accuracy,
        "unknown_cells": unknown,
        "wrong_cells": total - correct - unknown,
    }
