"""Score a cleaned batch against the ground truth (the clean data before faults were injected).

Each output cell is one of:
  * correct  - matches the truth after normalisation: numbers within tolerance (price 10%,
               quantity exact), timestamps within 10 minutes, text exactly; a value missing
               in the truth that the output also leaves missing/'unknown' is correct too
  * unknown  - output says missing/'unknown' but the truth had a value: the information was
               lost and not recovered, but nothing false was written
  * wrong    - output holds a value that differs from the truth (an incorrect repair)
"""
import pandas as pd

from pipeline.transformation import ORDER_COLUMNS

COMPARE = [c for c in ORDER_COLUMNS if c != "order_id"]
UNKNOWN = {"unknown", "CUST-00000"}


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    out = df[ORDER_COLUMNS].copy()
    for col in ORDER_COLUMNS:
        out[col] = out[col].astype("string").str.strip()
    out["quantity"] = pd.to_numeric(out["quantity"], errors="coerce")
    out["unit_price"] = pd.to_numeric(out["unit_price"], errors="coerce")
    out["order_timestamp"] = pd.to_datetime(out["order_timestamp"], errors="coerce", format="mixed")
    return out.drop_duplicates("order_id").set_index("order_id")


def _is_unknown(got: pd.Series) -> pd.Series:
    return got.isna() | got.astype("string").isin(UNKNOWN).fillna(False).astype(bool)


def _cell_correct(col: str, got: pd.Series, true: pd.Series) -> pd.Series:
    true_missing = true.isna()
    got_unknown = _is_unknown(got)
    if col == "unit_price":
        match = (got - true).abs() <= 0.10 * true
    elif col == "quantity":
        match = got == true
    elif col == "order_timestamp":
        match = (got - true).abs() <= pd.Timedelta(minutes=10)
    else:
        match = got == true
    return (true_missing & got_unknown) | match.fillna(False).astype(bool)


def score_against_truth(output: pd.DataFrame | None, truth: pd.DataFrame) -> dict:
    truth_n = _normalise(truth)
    if output is None:
        return {"rows_out": 0, "rows_retained_pct": 0.0, "spurious_rows": 0, "cell_accuracy_pct": None,
                "unknown_cells": None, "wrong_cells": None}
    out_n = _normalise(output)
    common = out_n.index.intersection(truth_n.index)
    correct = unknown = total = 0
    for col in COMPARE:
        got, true = out_n.loc[common, col], truth_n.loc[common, col]
        ok = _cell_correct(col, got, true)
        correct += int(ok.sum())
        unknown += int((~ok & _is_unknown(got)).sum())
        total += len(ok)
    return {
        "rows_out": len(out_n),
        "rows_retained_pct": round(100 * len(common) / len(truth_n), 2),
        "spurious_rows": int(len(out_n.index.difference(truth_n.index))),
        "cell_accuracy_pct": round(100 * correct / total, 2) if total else None,
        "unknown_cells": unknown,
        "wrong_cells": total - correct - unknown,
    }
