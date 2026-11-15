"""Read the three data sources for one day (the "extract" step)."""
import json

import pandas as pd
import requests

from pipeline.db import connect
from pipeline.exceptions import SourceUnavailableError
from pipeline.logging_utils import get_logger


def extract_orders(ctx):
    """Read the day's orders CSV file, everything as text (so AutoHeal sees values exactly as received)."""
    path = ctx.config["paths"]["raw_orders_dir"] / f"orders_{ctx.batch_date}.csv"
    if not path.exists():
        raise SourceUnavailableError(f"Orders file not found: {path.name}")
    orders = pd.read_csv(path, dtype=str)
    ctx.record(rows_out=len(orders), source_file=path.name)
    return orders


def extract_products(ctx):
    """Read the product list from the products database."""
    db_path = ctx.config["paths"]["products_db"]
    if not db_path.exists():
        raise SourceUnavailableError(f"Products database not found: {db_path.name}")
    with connect(db_path) as conn:
        products = pd.read_sql_query(
            "SELECT product_id, product_name, category, list_price_usd, cost_price_usd FROM products", conn)
    ctx.record(rows_out=len(products))
    return products


def extract_exchange_rates(ctx):
    """Get the day's exchange rates from the website. If it is down, use the saved copy;
    if there is no saved copy, use the default rates from the config file.
    The source used ("api", "cache" or "default") is recorded."""
    api = ctx.config["api"]
    base = api["base_currency"]
    cache_path = ctx.config["paths"]["rates_cache"]
    cache = {}
    if cache_path.exists():
        cache = json.loads(cache_path.read_text())

    try:
        url = api["exchange_rates_url"].rstrip("/") + "/" + ctx.batch_date
        params = {"from": base, "to": ",".join(api["symbols"])}
        response = requests.get(url, params=params, timeout=api["timeout_seconds"])
        response.raise_for_status()
        rates = response.json()["rates"]
        source = "api"
        # save a copy for days when the website is down
        cache[ctx.batch_date] = rates
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=2, sort_keys=True))
    except (requests.RequestException, KeyError, ValueError) as exc:
        get_logger().warning("[extract_exchange_rates] API unavailable (%s); using fallback", exc)
        if ctx.batch_date in cache:
            rates = cache[ctx.batch_date]
            source = "cache"
        else:
            rates = {}
            for currency in ctx.config["default_rates"]:
                if currency != base:
                    rates[currency] = ctx.config["default_rates"][currency]
            source = "default"

    rates = dict(rates)
    rates[base] = 1.0         # 1 USD = 1 USD
    ctx.record(rows_out=len(rates), rate_source=source)
    return {"base": base, "rates": rates, "source": source}
