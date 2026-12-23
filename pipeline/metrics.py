"""Evaluation metrics: compare what AutoHeal did with the answer key of injected faults.

A fault is a place (order ID + column) with a known type and cause. For each fault:
  * found?       AutoHeal logged something at that place
  * type right?  it named the right kind of problem (e.g. "Outlier")
  * cause right? it also gave the right reason (e.g. "Decimal-shift error")
  * outcome      fixed / unknown / held / set_aside / wrong / missed

Outcomes:
  fixed      repaired automatically, and the value matches the truth
  unknown    marked "unknown" instead of guessing
  held       a person has to decide (or had to approve it)
  set_aside  put in quarantine
  wrong      repaired automatically with a wrong value
  missed     never noticed
"""
import numpy as np
import pandas as pd
from scipy import stats

from pipeline.evaluation import UNKNOWN, cell_correct
from pipeline.quality import is_missing

ROW = "(entire row)"
SCHEMA_DRIFT = "Schema Drift"
COPIES = ["Near Duplicate", "Subtle: late duplicate"]     # an extra order under a new ID
OUTCOMES = ["fixed", "unknown", "held", "set_aside", "wrong", "missed"]

# cause in the answer key -> how a correct diagnosis text starts
EXPECTED_DIAGNOSIS = {
    "random": ("MCAR-like", "1 missing", "2 missing"),      # 1-2 missing: "too few to test; treated as random"
    "format": ("Schema violation",),
    "decimal_shift": ("Decimal-shift error",),
    "quantity": ("Contextual anomaly: quantity",),
    "exact_copy": ("Exact copy",),
    "resubmitted": ("High similarity",),
    "renamed": ("Source column",),
    "subtle": ("",),       # noticing it at all is enough
}


def natural_labels(orders):
    """Problems a generated day has before any damage: missing payment methods and duplicate rows."""
    labels = []
    unique = orders.drop_duplicates()
    for order_id in unique.loc[is_missing(unique["payment_method"]), "order_id"]:
        labels.append({"order_id": order_id, "column": "payment_method", "issue_type": "Missing Value",
                       "cause": "random", "source": None, "natural": True})
    for order_id in orders.loc[orders.duplicated(), "order_id"]:
        labels.append({"order_id": order_id, "column": ROW, "issue_type": "Duplicate Record",
                       "cause": "exact_copy", "source": None, "natural": True})
    return labels


def value_correct(col, value, true):
    """Is one repaired value right? Uses the same tolerances as score_against_truth."""
    got = pd.Series([value])
    expected = pd.Series([true])
    if col in ["quantity", "unit_price"]:
        got = pd.to_numeric(got, errors="coerce")
        expected = pd.to_numeric(expected, errors="coerce")
    elif col == "order_timestamp":
        got = pd.to_datetime(got, errors="coerce")
        expected = pd.to_datetime(expected, errors="coerce")
    return bool(cell_correct(col, got, expected).iloc[0])


def group_repairs(repairs):
    """{(order ID, column): list of its log entries, in order}"""
    places = {}
    for r in repairs:
        key = (r["order_id"], r["column_name"])
        if key not in places:
            places[key] = []
        places[key].append(r)
    return places


def repair_is_right(repair, label, truth):
    """Was this automatic repair correct? truth is indexed by order ID."""
    if repair["issue_type"] == SCHEMA_DRIFT:
        return repair["old_value"] == label["source"]
    if repair["column_name"] == ROW:
        return True      # a row that really was a copy has been removed
    true = truth.at[repair["order_id"], repair["column_name"]]
    return value_correct(repair["column_name"], repair["new_value"], true)


def fault_outcome(entries, label, truth):
    if len(entries) == 0:
        return "missed"
    last = entries[-1]
    if last["decision"] in ["pending_review", "approved", "rejected"]:
        return "held"
    if last["decision"] in ["quarantined", "rolled_back"]:
        return "set_aside"
    if last["new_value"] in UNKNOWN:
        return "unknown"
    if repair_is_right(last, label, truth):
        return "fixed"
    return "wrong"


def score_faults(labels, repairs, truth):
    """Returns (one row per fault, one row per false detection, automatic repair counts).

    Other faults inside a near-duplicate copy are not scored: once the copy is removed
    there is nothing left to repair.
    """
    truth = truth.drop_duplicates("order_id").set_index("order_id")
    copies = set()
    for label in labels:
        if label["issue_type"] in COPIES:
            copies.add(label["order_id"])
    places = group_repairs(repairs)

    faults = []
    known = {}
    for label in labels:
        if label["order_id"] in copies and label["column"] != ROW:
            continue
        key = (label["order_id"], label["column"])
        known[key] = label
        entries = places.get(key, [])
        found = len(entries) > 0
        type_right = found and entries[0]["issue_type"] == label["issue_type"]
        cause_right = type_right and entries[0]["diagnosis"].startswith(EXPECTED_DIAGNOSIS[label["cause"]])
        faults.append({"order_id": label["order_id"], "column": label["column"], "issue_type": label["issue_type"],
                       "cause": label["cause"], "natural": label.get("natural", False), "found": found,
                       "type_right": type_right, "cause_right": cause_right,
                       "outcome": fault_outcome(entries, label, truth)})

    false_detections = []
    auto = {"auto_repairs": 0, "wrong_repairs": 0, "unneeded_repairs": 0}
    for key in places:
        if key[0] in copies and key[1] != ROW:
            continue
        last = places[key][-1]
        if key not in known:
            false_detections.append({"order_id": key[0], "column": key[1], "issue_type": last["issue_type"],
                                     "decision": last["decision"]})
        if last["decision"] != "auto_applied":
            continue
        auto["auto_repairs"] += 1
        if key not in known:
            auto["unneeded_repairs"] += 1
        elif last["new_value"] not in UNKNOWN and not repair_is_right(last, known[key], truth):
            auto["wrong_repairs"] += 1
    return faults, false_detections, auto


def baseline_fixed(output, label, truth):
    """Did the normal cleaner end up with the right value at this fault?"""
    if output is None:
        return False
    if label["issue_type"] in COPIES:
        return label["order_id"] not in output.index
    if label["column"] == ROW:
        return True          # it removes exact copies
    if label["order_id"] not in output.index:
        return False
    true = truth.at[label["order_id"], label["column"]]
    return value_correct(label["column"], output.at[label["order_id"], label["column"]], true)


def percent(part, whole):
    if whole == 0:
        return None
    return 100.0 * part / whole


def precision_recall_f1(true_pos, false_pos, false_neg):
    """In percent. None when it cannot be worked out (nothing found / nothing to find)."""
    precision = percent(true_pos, true_pos + false_pos)
    recall = percent(true_pos, true_pos + false_neg)
    if precision is None or recall is None:
        return precision, recall, None
    if precision + recall == 0:
        return precision, recall, 0.0
    return precision, recall, 2 * precision * recall / (precision + recall)


def mean_and_ci(values):
    """Mean and 95% confidence interval over the seeds (Student's t)."""
    x = np.array([v for v in values if v is not None and not pd.isna(v)], dtype=float)
    if len(x) == 0:
        return None, None, None
    mean = float(x.mean())
    if len(x) == 1:
        return mean, None, None
    half = float(stats.t.ppf(0.975, len(x) - 1) * x.std(ddof=1) / np.sqrt(len(x)))
    return mean, mean - half, mean + half
