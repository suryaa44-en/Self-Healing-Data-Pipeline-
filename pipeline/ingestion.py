"""Extract tasks: read the three sources for one batch date."""
import json

import pandas as pd
import requests

from pipeline.db import connect
from pipeline.exceptions import SourceUnavailableError
from pipeline.logging_utils import get_logger


def extract_orders(ctx) -> pd.DataFrame:
    path = ctx.config["paths"]["raw_orders_dir"] / f"orders_{ctx.batch_date}.csv"
    if not path.exists():
        raise SourceUnavailableError(f"Orders file not found: {path.name}")
    orders = pd.read_csv(path, dtype=str)  # as text, so the healer sees values exactly as received
    ctx.record(rows_out=len(orders), source_file=path.name)
    return orders


def extract_products(ctx) -> pd.DataFrame:
    db_path = ctx.config["paths"]["products_db"]
    if not db_path.exists():
        raise SourceUnavailableError(f"Products database not found: {db_path.name}")
    with connect(db_path) as conn:
        products = pd.read_sql_query(
            "SELECT product_id, product_name, category, list_price_usd, cost_price_usd FROM products", conn)
    ctx.record(rows_out=len(products))
    return products


def extract_exchange_rates(ctx) -> dict:
    """Fetch the day's rates from the API; fall back to cache, then to configured defaults.

    The fallback keeps the pipeline usable offline. The rate_source stat is
    stored in metadata so later phases can detect stale rates.
    """
    api = ctx.config["api"]
    base = api["base_currency"]
    cache_path = ctx.config["paths"]["rates_cache"]
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}

    try:
        resp = requests.get(f"{api['exchange_rates_url'].rstrip('/')}/{ctx.batch_date}",
                            params={"from": base, "to": ",".join(api["symbols"])},
                            timeout=api["timeout_seconds"])
        resp.raise_for_status()
        rates, source = resp.json()["rates"], "api"
        cache[ctx.batch_date] = rates
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=2, sort_keys=True))
    except (requests.RequestException, KeyError, ValueError) as exc:
        get_logger().warning("[extract_exchange_rates] API unavailable (%s); using fallback", exc)
        if ctx.batch_date in cache:
            rates, source = cache[ctx.batch_date], "cache"
        else:
            rates, source = {k: v for k, v in ctx.config["default_rates"].items() if k != base}, "default"

    rates = {**rates, base: 1.0}
    ctx.record(rows_out=len(rates), rate_source=source)
    return {"base": base, "rates": rates, "source": source}
