import pandas as pd
import pytest

from conftest import make_orders
from pipeline.exceptions import SchemaValidationError
from pipeline.transformation import clean_orders_df, daily_summary_df, enrich_orders_df

PRODUCTS = pd.DataFrame([{"product_id": "P001", "product_name": "Book", "category": "Books", "cost_price_usd": 4.0}])
RATES = {"base": "USD", "rates": {"USD": 1.0, "INR": 95.0, "EUR": 0.8}, "source": "api"}


def test_valid_rows_pass_through():
    clean, rejected, stats = clean_orders_df(make_orders({}, {}))
    assert len(clean) == 2 and rejected.empty
    assert stats["rows_out"] == 2


def test_exact_duplicates_are_removed():
    raw = pd.concat([make_orders({}), make_orders({})])
    clean, _, stats = clean_orders_df(raw)
    assert len(clean) == 1
    assert stats["exact_duplicates_removed"] == 1


def test_invalid_rows_are_quarantined_with_reason():
    raw = make_orders({}, {"quantity": 0}, {"unit_price": -5}, {"product_id": None}, {"quantity": "abc"})
    clean, rejected, _ = clean_orders_df(raw)
    assert list(clean["order_id"]) == ["ORD-1"]
    assert sorted(rejected["reject_reason"]) == ["invalid_price", "invalid_quantity",
                                                  "missing_key_field", "missing_key_field"]


def test_conflicting_order_id_is_rejected():
    raw = make_orders({}, {"quantity": 3}).assign(order_id="ORD-1")
    clean, rejected, _ = clean_orders_df(raw)
    assert len(clean) == 1
    assert list(rejected["reject_reason"]) == ["duplicate_order_id"]


def test_text_is_normalised_and_missing_payment_filled():
    clean, _, _ = clean_orders_df(make_orders({"currency": " usd ", "payment_method": None, "status": "COMPLETED"}))
    row = clean.iloc[0]
    assert (row["currency"], row["payment_method"], row["status"]) == ("USD", "unknown", "completed")


def test_missing_column_raises_schema_error():
    raw = make_orders({}).rename(columns={"unit_price": "price"})
    with pytest.raises(SchemaValidationError) as err:
        clean_orders_df(raw)
    assert err.value.missing_columns == ["unit_price"]
    assert err.value.extra_columns == ["price"]


def test_enrich_converts_currency_and_computes_profit():
    clean, _, _ = clean_orders_df(make_orders({"currency": "EUR", "unit_price": 8.0, "quantity": 2}))
    enriched, rejected = enrich_orders_df(clean, PRODUCTS, RATES, "2026-09-01")
    row = enriched.iloc[0]
    assert rejected.empty
    assert row["unit_price_usd"] == pytest.approx(10.0)
    assert row["revenue_usd"] == pytest.approx(20.0)
    assert row["revenue_inr"] == pytest.approx(1900.0)
    assert row["profit_usd"] == pytest.approx(12.0)
    assert row["order_date"] == "2026-09-01" and row["order_hour"] == 10


def test_enrich_rejects_unknown_product_and_currency():
    clean, _, _ = clean_orders_df(make_orders({}, {"product_id": "P999"}, {"currency": "JPY"}))
    enriched, rejected = enrich_orders_df(clean, PRODUCTS, RATES, "2026-09-01")
    assert len(enriched) == 1
    assert sorted(rejected["reject_reason"]) == ["unknown_product", "unsupported_currency"]


def test_summary_counts_only_completed_orders():
    clean, _, _ = clean_orders_df(make_orders({}, {"status": "cancelled"}))
    enriched, _ = enrich_orders_df(clean, PRODUCTS, RATES, "2026-09-01")
    summary = daily_summary_df(enriched, "2026-09-01")
    assert summary["orders"].sum() == 1
    assert summary["revenue_usd"].sum() == pytest.approx(20.0)
