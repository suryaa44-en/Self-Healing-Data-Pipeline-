from datetime import date

import pandas as pd
import pytest

from pipeline import ollama
from pipeline.config import load_config
from pipeline.datagen import generate


@pytest.fixture
def config(tmp_path, monkeypatch):
    """Config whose data paths all live in a temp dir; API pointed at an unreachable host."""
    cfg = load_config()
    monkeypatch.setattr(ollama, "ask", lambda *args: None)       # tests never use the real AI
    cfg["paths"] = {k: tmp_path / v.name for k, v in cfg["paths"].items()}
    cfg["api"]["exchange_rates_url"] = "http://127.0.0.1:9"
    cfg["api"]["timeout_seconds"] = 1
    cfg["orchestration"]["retry_base_delay_seconds"] = 0
    cfg["generator"]["base_orders_per_day"] = 50
    return cfg


@pytest.fixture
def generated(config):
    generate(config, date(2026, 9, 1), 2)
    return config


def make_orders(*overrides: dict) -> pd.DataFrame:
    """One valid order per override dict; each dict replaces fields of the default row."""
    base = {
        "customer_id": "CUST-00001", "product_id": "P001", "quantity": 2,
        "unit_price": 10.0, "currency": "USD", "order_timestamp": "2026-09-01T10:00:00",
        "country": "USA", "payment_method": "card", "status": "completed",
    }
    return pd.DataFrame([{"order_id": f"ORD-{i + 1}", **base, **o} for i, o in enumerate(overrides or [{}])])
