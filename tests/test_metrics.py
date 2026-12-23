from datetime import date

import numpy as np
import pandas as pd
import pytest

from pipeline.datagen import generate_orders_for_day, generate_products, special_day
from pipeline.faults import HARD_SCENARIOS, RENAMES, SCENARIOS
from pipeline.metrics import mean_and_ci, natural_labels, precision_recall_f1, score_faults, value_correct
from pipeline.powerbi import export_tables

RATES = {"USD": 1.0, "INR": 95.0, "EUR": 0.86, "GBP": 0.74}


def fault(order_id, column, issue, cause, source=None):
    return {"order_id": order_id, "column": column, "issue_type": issue, "cause": cause, "source": source}


def repair(order_id, column, issue, diagnosis, new, decision="auto_applied", old=None):
    return {"order_id": order_id, "column_name": column, "issue_type": issue, "diagnosis": diagnosis,
            "old_value": old, "new_value": new, "decision": decision}


@pytest.fixture
def clean():
    df = generate_orders_for_day(date(2026, 10, 6), generate_products(50, 42), RATES, 42, 300)
    return df.drop_duplicates().astype(str).replace("None", np.nan).reset_index(drop=True)


@pytest.fixture
def truth():
    return pd.DataFrame({"order_id": ["A", "B", "C", "D", "E", "F"], "unit_price": ["100.00"] * 6,
                         "quantity": ["2"] * 6, "country": ["India"] * 6})


def test_every_outcome_is_recognised(truth):
    labels = [fault("A", "unit_price", "Outlier", "decimal_shift"), fault("B", "quantity", "Outlier", "quantity"),
              fault("C", "country", "Missing Value", "random"), fault("D", "unit_price", "Missing Value", "random"),
              fault("E", "country", "Missing Value", "random"), fault("F", "country", "Missing Value", "random")]
    repairs = [repair("A", "unit_price", "Outlier", "Decimal-shift error: x", "101.00"),
               repair("B", "quantity", "Outlier", "Contextual anomaly: quantity 99", "15", "pending_review"),
               repair("C", "country", "Missing Value", "MAR-like: x", "USA"),
               repair("D", "unit_price", "Missing Value", "MCAR-like: x", None, "quarantined"),
               repair("E", "country", "Missing Value", "MCAR-like: x", "unknown")]
    faults, false_detections, auto = score_faults(labels, repairs, truth)
    assert [f["outcome"] for f in faults] == ["fixed", "held", "wrong", "set_aside", "unknown", "missed"]
    assert [f["cause_right"] for f in faults] == [True, True, False, True, True, False]   # C: wrong cause, F: missed
    assert false_detections == []
    assert auto == {"auto_repairs": 3, "wrong_repairs": 1, "unneeded_repairs": 0}


def test_repairing_a_healthy_value_is_a_false_detection(truth):
    faults, false_detections, auto = score_faults(
        [], [repair("A", "(entire row)", "Near Duplicate", "High similarity", None)], truth)
    assert faults == []
    assert len(false_detections) == 1
    assert auto["unneeded_repairs"] == 1


def test_wrong_column_mapping_is_wrong(truth):
    labels = [fault("*", "unit_price", "Schema Drift", "renamed", "price")]
    for source, expected in [("price", "fixed"), ("qty", "wrong")]:
        faults, _, _ = score_faults(labels, [repair("*", "unit_price", "Schema Drift", "Source column x",
                                                    "unit_price", old=source)], truth)
        assert faults[0]["outcome"] == expected


def test_value_tolerances():
    assert value_correct("unit_price", "109", "100")
    assert not value_correct("unit_price", "111", "100")
    assert value_correct("order_timestamp", "2026-10-06T10:09:00", "2026-10-06T10:00:00")
    assert not value_correct("quantity", "3", "2")


def test_answer_key_matches_the_real_damage(clean):
    """Every labelled cell really changed, and every changed cell is labelled."""
    for name in ["mixed_quality", "outliers", "subtle"]:
        labels = []
        dirty, _ = {**SCENARIOS, **HARD_SCENARIOS}[name][1](clean, np.random.default_rng(3), labels)
        before = clean.set_index("order_id")
        after = dirty.drop_duplicates("order_id").set_index("order_id").reindex(before.index)
        same = (before == after) | (before.isna() & after.isna())
        changed = {(order_id, col) for order_id in same.index for col in same.columns if not same.at[order_id, col]}
        cells = {(x["order_id"], x["column"]) for x in labels if x["column"] != "(entire row)"}
        assert changed == cells
        extra_rows = sum(x["column"] == "(entire row)" for x in labels)
        assert len(dirty) == len(clean) + extra_rows


def test_asking_for_labels_does_not_change_the_damage(clean):
    for name in SCENARIOS:
        a, _ = SCENARIOS[name][1](clean, np.random.default_rng(5))
        labels = []
        b, _ = SCENARIOS[name][1](clean, np.random.default_rng(5), labels)
        pd.testing.assert_frame_equal(a, b)
        assert len(labels) >= len(RENAMES) or name in ["price_drift", "volume_drop"]


def test_natural_labels():
    orders = pd.DataFrame({"order_id": ["A", "B", "B"], "payment_method": [np.nan, "card", "card"]})
    found = [(x["order_id"], x["column"]) for x in natural_labels(orders)]
    assert found == [("A", "payment_method"), ("B", "(entire row)")]


def test_precision_recall_and_interval():
    assert precision_recall_f1(8, 2, 8) == pytest.approx((80.0, 50.0, 61.538), abs=0.01)
    assert precision_recall_f1(0, 0, 5) == (None, 0.0, None)
    mean, low, high = mean_and_ci([1, 2, 3, None])
    assert mean == 2 and low == pytest.approx(-0.484, abs=0.001) and high == pytest.approx(4.484, abs=0.001)


def test_special_days_are_off_by_default_and_bigger_when_on():
    products = generate_products(50, 42)
    festival = next(d for d in pd.date_range("2026-01-01", periods=365).date if special_day(d, 42) == "festival")
    normal = generate_orders_for_day(festival, products, RATES, 42, 300)
    busy = generate_orders_for_day(festival, products, RATES, 42, 300, special_days=True)
    assert len(busy) > 1.8 * len(normal)


def test_evaluation_tables_reach_power_bi(config):
    folder = config["paths"]["evaluation_dir"]
    folder.mkdir(parents=True)
    pd.DataFrame({"metric": ["x"]}).to_csv(folder / "evaluation_summary.csv", index=False)
    export_tables(config)
    assert (config["paths"]["powerbi_dir"] / "evaluation_summary.csv").exists()
