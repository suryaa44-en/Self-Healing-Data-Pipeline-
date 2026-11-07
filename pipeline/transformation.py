"""Validate, clean and enrich orders.

The *_df functions are pure (DataFrame in, DataFrame out) so they can be unit
tested; the task wrappers at the bottom connect them to the orchestrator.
Bad rows are never silently dropped: they are returned with a reject_reason
and loaded into a quarantine table.
"""
import numpy as np
import pandas as pd

from pipeline.exceptions import SchemaValidationError

ORDER_COLUMNS = ["order_id", "customer_id", "product_id", "quantity", "unit_price", "currency",
                 "order_timestamp", "country", "payment_method", "status"]
KEY_FIELDS = ["order_id", "product_id", "quantity", "unit_price", "order_timestamp", "currency"]
TEXT_COLUMNS = ["order_id", "customer_id", "product_id", "currency", "country", "payment_method", "status"]

FACT_COLUMNS = ["batch_date", "order_id", "customer_id", "product_id", "product_name", "category",
                "quantity", "unit_price", "currency", "unit_price_usd", "revenue_usd", "revenue_inr",
                "cost_usd", "profit_usd", "order_timestamp", "order_date", "order_hour", "country",
                "payment_method", "status", "fx_rate_source"]


def _flag(reason: pd.Series, mask: pd.Series, label: str) -> None:
    """Set reason=label where mask is true and no earlier reason was set."""
    reason.loc[mask.fillna(False).astype(bool) & reason.isna()] = label


def clean_orders_df(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    missing = set(ORDER_COLUMNS) - set(raw.columns)
    extra = set(raw.columns) - set(ORDER_COLUMNS)
    if missing:
        raise SchemaValidationError(f"Orders data is missing columns {sorted(missing)}"
                                    f" (unexpected columns: {sorted(extra)})", missing, extra)

    df = raw[ORDER_COLUMNS].drop_duplicates().copy()
    exact_duplicates = len(raw) - len(df)

    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["unit_price"] = pd.to_numeric(df["unit_price"], errors="coerce")
    df["order_timestamp"] = pd.to_datetime(df["order_timestamp"], errors="coerce")
    for col in TEXT_COLUMNS:
        df[col] = df[col].astype("string").str.strip().replace("", pd.NA)
    df["currency"] = df["currency"].str.upper()
    df["payment_method"] = df["payment_method"].str.lower().fillna("unknown")
    df["status"] = df["status"].str.lower()

    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    _flag(reason, df[KEY_FIELDS].isna().any(axis=1), "missing_key_field")
    _flag(reason, df["order_id"].duplicated(keep="first"), "duplicate_order_id")
    _flag(reason, (df["quantity"] <= 0) | (df["quantity"] % 1 != 0), "invalid_quantity")
    _flag(reason, df["unit_price"] <= 0, "invalid_price")

    clean = df[reason.isna()].copy()
    clean["quantity"] = clean["quantity"].astype(int)
    rejected = df[reason.notna()].assign(reject_reason=reason[reason.notna()], rejected_stage="clean")
    stats = {"rows_in": len(raw), "exact_duplicates_removed": exact_duplicates,
             "rows_rejected": len(rejected), "rows_out": len(clean),
             "unexpected_columns": sorted(extra)}
    return clean, rejected, stats


def enrich_orders_df(orders: pd.DataFrame, products: pd.DataFrame, rates_info: dict,
                     batch_date: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Join product details and convert prices to USD/INR. Rates are 1 USD = x."""
    rates = rates_info["rates"]
    merged = orders.merge(products, on="product_id", how="left", indicator=True)

    reason = pd.Series(pd.NA, index=merged.index, dtype="string")
    _flag(reason, merged["_merge"] == "left_only", "unknown_product")
    _flag(reason, ~merged["currency"].isin(list(rates)), "unsupported_currency")
    merged = merged.drop(columns="_merge")

    ok = merged[reason.isna()].copy()
    fx = ok["currency"].map(rates).astype(float)
    ok["unit_price_usd"] = (ok["unit_price"] / fx).round(4)
    ok["revenue_usd"] = (ok["quantity"] * ok["unit_price_usd"]).round(2)
    ok["revenue_inr"] = (ok["revenue_usd"] * rates.get("INR", np.nan)).round(2)
    ok["cost_usd"] = (ok["quantity"] * ok["cost_price_usd"]).round(2)
    ok["profit_usd"] = (ok["revenue_usd"] - ok["cost_usd"]).round(2)
    ok["order_date"] = ok["order_timestamp"].dt.strftime("%Y-%m-%d")
    ok["order_hour"] = ok["order_timestamp"].dt.hour
    ok["batch_date"] = batch_date
    ok["fx_rate_source"] = rates_info["source"]

    rejected = merged[reason.notna()][ORDER_COLUMNS].assign(
        reject_reason=reason[reason.notna()], rejected_stage="transform")
    return ok[FACT_COLUMNS].reset_index(drop=True), rejected


def daily_summary_df(orders: pd.DataFrame, batch_date: str) -> pd.DataFrame:
    completed = orders[orders["status"] == "completed"]
    summary = completed.groupby(["order_date", "category", "country"], as_index=False).agg(
        orders=("order_id", "nunique"),
        units=("quantity", "sum"),
        revenue_usd=("revenue_usd", "sum"),
        profit_usd=("profit_usd", "sum"),
    )
    summary[["revenue_usd", "profit_usd"]] = summary[["revenue_usd", "profit_usd"]].round(2)
    summary.insert(0, "batch_date", batch_date)
    return summary


# ---- orchestrator tasks -------------------------------------------------------

def clean_orders(ctx) -> dict:
    clean, rejected, stats = clean_orders_df(ctx.results["heal_orders"]["orders"])
    ctx.record(**stats)
    return {"orders": clean, "rejected": rejected}


def transform_orders(ctx) -> dict:
    cleaned = ctx.results["clean_orders"]["orders"]
    enriched, rejected = enrich_orders_df(cleaned, ctx.results["extract_products"],
                                          ctx.results["extract_exchange_rates"], ctx.batch_date)
    ctx.record(rows_in=len(cleaned), rows_out=len(enriched), rows_rejected=len(rejected))
    return {"orders": enriched, "rejected": rejected}


def build_daily_summary(ctx) -> pd.DataFrame:
    orders = ctx.results["transform_orders"]["orders"]
    summary = daily_summary_df(orders, ctx.batch_date)
    ctx.record(rows_in=len(orders), rows_out=len(summary))
    return summary
