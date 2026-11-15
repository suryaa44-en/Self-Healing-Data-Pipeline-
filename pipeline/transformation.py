"""Clean and enrich orders (the steps after AutoHeal).

The *_df functions take a table and return a table (easy to test). The task
functions at the bottom connect them to the pipeline. Bad rows are never thrown
away silently: they get a reject_reason and go to the quarantine table.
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


def flag(reason, mask, label):
    """Write `label` into `reason` where mask is True and no reason was given yet."""
    mask = mask.fillna(False).astype(bool)
    reason.loc[mask & reason.isna()] = label


def clean_orders_df(raw):
    """Returns (clean rows, rejected rows, stats)."""
    missing = []
    for c in ORDER_COLUMNS:
        if c not in raw.columns:
            missing.append(c)
    extra = []
    for c in raw.columns:
        if c not in ORDER_COLUMNS:
            extra.append(c)
    if missing:
        raise SchemaValidationError(f"Orders data is missing columns {sorted(missing)}"
                                    f" (unexpected columns: {sorted(extra)})", missing, extra)

    # 1. remove exact copies
    df = raw[ORDER_COLUMNS].drop_duplicates().copy()
    exact_duplicates = len(raw) - len(df)

    # 2. turn text into numbers and dates (anything unreadable becomes empty)
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["unit_price"] = pd.to_numeric(df["unit_price"], errors="coerce")
    df["order_timestamp"] = pd.to_datetime(df["order_timestamp"], errors="coerce")

    # 3. tidy text: remove spaces, fix upper/lower case
    for col in TEXT_COLUMNS:
        df[col] = df[col].astype("string").str.strip().replace("", pd.NA)
    df["currency"] = df["currency"].str.upper()
    df["payment_method"] = df["payment_method"].str.lower().fillna("unknown")
    df["status"] = df["status"].str.lower()

    # 4. give every bad row a reason (the first reason found wins)
    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    flag(reason, df[KEY_FIELDS].isna().any(axis=1), "missing_key_field")
    flag(reason, df["order_id"].duplicated(keep="first"), "duplicate_order_id")
    flag(reason, (df["quantity"] <= 0) | (df["quantity"] % 1 != 0), "invalid_quantity")
    flag(reason, df["unit_price"] <= 0, "invalid_price")

    clean = df[reason.isna()].copy()
    clean["quantity"] = clean["quantity"].astype(int)
    rejected = df[reason.notna()].copy()
    rejected["reject_reason"] = reason[reason.notna()]
    rejected["rejected_stage"] = "clean"
    stats = {"rows_in": len(raw), "exact_duplicates_removed": exact_duplicates,
             "rows_rejected": len(rejected), "rows_out": len(clean),
             "unexpected_columns": sorted(extra)}
    return clean, rejected, stats


def enrich_orders_df(orders, products, rates_info, batch_date):
    """Add product details and convert prices to USD and INR. Rates are 1 USD = x."""
    rates = rates_info["rates"]
    merged = orders.merge(products, on="product_id", how="left", indicator=True)

    reason = pd.Series(pd.NA, index=merged.index, dtype="string")
    flag(reason, merged["_merge"] == "left_only", "unknown_product")
    flag(reason, ~merged["currency"].isin(list(rates.keys())), "unsupported_currency")
    merged = merged.drop(columns="_merge")

    ok = merged[reason.isna()].copy()
    rate = ok["currency"].map(rates).astype(float)
    ok["unit_price_usd"] = (ok["unit_price"] / rate).round(4)
    ok["revenue_usd"] = (ok["quantity"] * ok["unit_price_usd"]).round(2)
    ok["revenue_inr"] = (ok["revenue_usd"] * rates.get("INR", np.nan)).round(2)
    ok["cost_usd"] = (ok["quantity"] * ok["cost_price_usd"]).round(2)
    ok["profit_usd"] = (ok["revenue_usd"] - ok["cost_usd"]).round(2)
    ok["order_date"] = ok["order_timestamp"].dt.strftime("%Y-%m-%d")
    ok["order_hour"] = ok["order_timestamp"].dt.hour
    ok["batch_date"] = batch_date
    ok["fx_rate_source"] = rates_info["source"]

    rejected = merged[reason.notna()][ORDER_COLUMNS].copy()
    rejected["reject_reason"] = reason[reason.notna()]
    rejected["rejected_stage"] = "transform"
    return ok[FACT_COLUMNS].reset_index(drop=True), rejected


def daily_summary_df(orders, batch_date):
    """Totals per date, category and country (completed orders only)."""
    completed = orders[orders["status"] == "completed"]
    groups = completed.groupby(["order_date", "category", "country"], as_index=False)
    summary = groups.agg(orders=("order_id", "nunique"),       # number of different orders
                         units=("quantity", "sum"),
                         revenue_usd=("revenue_usd", "sum"),
                         profit_usd=("profit_usd", "sum"))
    summary["revenue_usd"] = summary["revenue_usd"].round(2)
    summary["profit_usd"] = summary["profit_usd"].round(2)
    summary.insert(0, "batch_date", batch_date)
    return summary


# ---- pipeline tasks ----------------------------------------------------------------------

def clean_orders(ctx):
    clean, rejected, stats = clean_orders_df(ctx.results["heal_orders"]["orders"])
    ctx.record(**stats)
    return {"orders": clean, "rejected": rejected}


def transform_orders(ctx):
    cleaned = ctx.results["clean_orders"]["orders"]
    enriched, rejected = enrich_orders_df(cleaned, ctx.results["extract_products"],
                                          ctx.results["extract_exchange_rates"], ctx.batch_date)
    ctx.record(rows_in=len(cleaned), rows_out=len(enriched), rows_rejected=len(rejected))
    return {"orders": enriched, "rejected": rejected}


def build_daily_summary(ctx):
    orders = ctx.results["transform_orders"]["orders"]
    summary = daily_summary_df(orders, ctx.batch_date)
    ctx.record(rows_in=len(orders), rows_out=len(summary))
    return summary
