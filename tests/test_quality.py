import pandas as pd
import pytest

from pipeline.datagen import generate_orders_for_day, generate_products
from pipeline.faults import inject_faults
from pipeline.quality import _fix_format, detect_issues, quality_score, repair

RATES = {"USD": 1.0, "INR": 95.0, "EUR": 0.86, "GBP": 0.74}


@pytest.fixture
def data():
    products = generate_products(50, seed=42)
    clean = generate_orders_for_day(pd.Timestamp("2026-09-15").date(), products, RATES, 42, 400)
    clean = clean.drop_duplicates().astype(str).replace("None", pd.NA)  # as read from CSV with dtype=str
    clean["payment_method"] = clean["payment_method"].fillna("card")
    return clean.reset_index(drop=True), products.set_index("product_id")["list_price_usd"]


def test_clean_data_has_no_issues(data):
    clean, prices = data
    issues = detect_issues(clean, prices, RATES)
    assert issues.empty
    assert quality_score(clean, issues) == 100.0


def test_injected_issues_are_detected(data):
    clean, prices = data
    dirty = inject_faults(clean, missing=20, duplicates=10, invalid=15, outliers=8)
    counts = detect_issues(dirty, prices, RATES)["issue_type"].value_counts()
    assert counts["Duplicate Record"] == 10
    # duplicated rows may copy an injected fault, so counts can exceed the injected number
    assert counts["Missing Value"] >= 20
    assert counts["Invalid Format"] >= 15
    assert counts["Outlier"] >= 8


def test_repair_leaves_no_issues(data):
    clean, prices = data
    dirty = inject_faults(clean)
    repaired, quarantined, actions = repair(dirty, prices, RATES)
    assert detect_issues(repaired, prices, RATES).empty
    assert len(repaired) + len(quarantined) == len(dirty) - 25  # 25 duplicates removed
    assert {a["issue"] for a in actions} >= {"Duplicate Record", "Invalid Format", "Outlier", "Missing Value"}


@pytest.mark.parametrize("col, value, expected", [
    ("order_timestamp", "15/09/2026 10:30", "2026-09-15T10:30:00"),
    ("currency", " inr$", "INR"),
    ("customer_id", "cust_42", "CUST-00042"),
    ("unit_price", "Rs.1,234.50", "1234.50"),
    ("country", "india", "India"),
    ("quantity", "3 pcs", "3"),
    ("order_id", "garbage", None),
])
def test_format_fixes(col, value, expected):
    assert _fix_format(col, value) == expected
