import os
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from pipeline.baseline import rule_based_clean
from pipeline.dag import build_pipeline
from pipeline.datagen import generate_orders_for_day, generate_products
from pipeline.evaluation import score_against_truth
from pipeline.exceptions import NeedsReviewError, SchemaValidationError
from pipeline.faults import inject_near_duplicates, scenario_price_drift, scenario_volume_drop
from pipeline.healing import engine as engine_module
from pipeline.healing.detection import BatchAnomalyModel, drift_checks, find_near_duplicates
from pipeline.healing.engine import AutoHealEngine
from pipeline.healing.features import batch_features
from pipeline.healing.recovery import fix_timestamp
from pipeline.healing.store import SCHEMA_DRIFT, HealingStore
from pipeline.quality import detect_issues

RATES = {"USD": 1.0, "INR": 95.0, "EUR": 0.86, "GBP": 0.74}
DAY = "2026-10-06"


@pytest.fixture(scope="module")
def products():
    return generate_products(50, seed=42)


@pytest.fixture(scope="module")
def prices(products):
    return products.set_index("product_id")["list_price_usd"]


def clean_day(products, day=DAY, n=400, seed=42):
    df = generate_orders_for_day(date.fromisoformat(day), products, RATES, seed, n)
    df = df.drop_duplicates().astype(str).replace("None", np.nan)
    df["payment_method"] = df["payment_method"].fillna("card")
    return df.reset_index(drop=True)


@pytest.fixture
def engine(config, prices):
    config["healing"]["auto_apply_confidence"] = 0.8
    return AutoHealEngine(config, HealingStore(config["paths"]["metadata_db"]), prices, model=None)


# ---- detection ---------------------------------------------------------------------

def test_near_duplicates_found_with_gap(products):
    clean = clean_day(products)
    dirty = inject_near_duplicates(clean, 5, np.random.default_rng(1))
    found = find_near_duplicates(dirty, 120)
    assert len(found) == 5
    assert found["gap_seconds"].between(5, 90).all()
    assert not find_near_duplicates(clean, 120).shape[0]


def test_anomaly_model_flags_volume_drop_not_normal_days(products):
    history = pd.DataFrame([batch_features(clean_day(products, f"2026-09-{d:02d}", seed=d), RATES)
                            for d in range(1, 21)])
    model = BatchAnomalyModel.fit(history)
    assert not any(model.score(r)["is_anomaly"] for r in history.to_dict("records"))
    normal = batch_features(clean_day(products, "2026-09-25", seed=99), RATES)
    assert not model.score(normal)["is_anomaly"]
    dropped, _ = scenario_volume_drop(clean_day(products, seed=99), np.random.default_rng(0), keep=0.3)
    result = model.score(batch_features(dropped, RATES))
    assert result["is_anomaly"] and "row_count" in result["unusual_features"]



def test_calendar_stops_festival_and_sale_alarms_but_still_finds_lost_orders(products):
    """A festival has 2.5x the orders and a sale has 20% lower prices. Neither is a fault."""
    days = [date(2026, 8, 1) + timedelta(days=i) for i in range(60)]
    calendar = {}
    for i in range(0, 50, 10):
        calendar[days[i]] = "festival"
        calendar[days[i + 5]] = "sale"
    calendar[days[56]] = "festival"
    calendar[days[57]] = "sale"

    def numbers(day, share_of_orders=1.0):
        n = 400
        if calendar.get(day) == "festival":
            n = 1000
        orders = clean_day(products, day.isoformat(), n=int(n * share_of_orders), seed=day.toordinal())
        if calendar.get(day) == "sale":
            orders["unit_price"] = (orders["unit_price"].astype(float) * 0.8).round(2).astype(str)
        row = batch_features(orders, RATES)
        row["batch_date"] = day.isoformat()
        return row

    history = pd.DataFrame([numbers(d) for d in days[:55]])
    festival, sale = days[56], days[57]
    with_calendar = BatchAnomalyModel.fit(history, calendar)
    without = BatchAnomalyModel.fit(history)
    assert with_calendar.usual_ratio("row_count", festival) > 2
    assert with_calendar.usual_ratio("mean_price_usd", sale) == pytest.approx(0.8, abs=0.08)
    for day in [festival, sale]:
        assert not with_calendar.score(numbers(day), day)["is_anomaly"]
    # 60% of the orders are lost on a festival: hidden without the calendar, found with it
    lost = numbers(festival, share_of_orders=0.4)
    assert "row_count" in with_calendar.score(lost, festival)["unusual_features"]
    assert "row_count" not in without.score(lost, festival)["unusual_features"]


def test_model_saved_by_an_older_version_is_ignored(products, tmp_path):
    history = pd.DataFrame([batch_features(clean_day(products, seed=s), RATES) for s in range(12)])
    model = BatchAnomalyModel.fit(history)
    model.save(tmp_path / "new.joblib")
    assert BatchAnomalyModel.load(tmp_path / "new.joblib") is not None
    del model.typical
    model.save(tmp_path / "old.joblib")
    assert BatchAnomalyModel.load(tmp_path / "old.joblib") is None


def test_wrong_country_goes_to_a_person(engine, products):
    dirty = clean_day(products)
    row = dirty.index[dirty["country"] == "India"][0]        # currency stays INR
    dirty.at[row, "country"] = "UK"
    result = engine.heal(dirty, DAY, RATES)
    found = [r for r in result.repairs if r["issue_type"] == "Country Mismatch"]
    assert len(found) == 1                                   # nothing else is reported
    assert found[0]["new_value"] == "India" and found[0]["decision"] == "pending_review"
    assert dirty.at[row, "order_id"] not in set(result.orders["order_id"])     # held back

    engine.store.decide(engine.store.pending(DAY)["id"].tolist(), "approved")
    fixed = engine.heal(dirty, DAY, RATES).orders.set_index("order_id")
    assert fixed.at[dirty.at[row, "order_id"], "country"] == "India"


def test_country_check_can_be_switched_off(engine, products):
    engine.cfg["check_country_currency"] = False
    dirty = clean_day(products)
    dirty["currency"] = "GBP"
    result = engine.heal(dirty, DAY, RATES)
    assert not any(r["issue_type"] == "Country Mismatch" for r in result.repairs)


def test_drift_detects_price_rise_only(products):
    ref = clean_day(products, "2026-09-01", n=2000, seed=5)
    same = clean_day(products, seed=6)
    risen, _ = scenario_price_drift(same, None)

    def frame(df):
        return pd.DataFrame({"unit_price_usd": df["unit_price"].astype(float) / df["currency"].map(RATES),
                             "quantity": df["quantity"].astype(float), "country": df["country"]})
    drifted = {d["column"] for d in drift_checks(frame(ref), frame(risen), 0.2, 0.001) if d["drifted"]}
    assert drifted == {"unit_price_usd"}
    assert not any(d["drifted"] for d in drift_checks(frame(ref), frame(same), 0.2, 0.001))


# ---- recovery ----------------------------------------------------------------------

def test_ambiguous_date_resolved_by_batch_date():
    value, conf, how = fix_timestamp("06/10/2026 14:30", "2026-10-06")
    assert value == "2026-10-06T14:30:00" and conf >= 0.8 and "batch date" in how
    value, conf, _ = fix_timestamp("06/10/2026 14:30", "2026-12-01")
    assert conf < 0.8


def test_engine_heals_mixed_faults_without_wrong_values(engine, products):
    from pipeline.faults import scenario_mixed_quality
    clean = clean_day(products)
    dirty, truth = scenario_mixed_quality(clean, np.random.default_rng(3))
    result = engine.heal(dirty, DAY, RATES)
    assert detect_issues(result.orders, engine.list_prices, RATES).empty
    assert result.summary["score_after"] == 100.0
    score = score_against_truth(result.orders, truth)
    assert score["wrong_cells"] == 0
    assert score["spurious_rows"] == 0          # near-duplicates removed
    decisions = {r["decision"] for r in result.repairs}
    assert "auto_applied" in decisions and "pending_review" in decisions


def test_decimal_shift_corrected_but_quantity_outlier_held(engine, products):
    dirty = clean_day(products)
    true_price = float(dirty.at[10, "unit_price"])
    dirty.at[10, "unit_price"] = f"{true_price * 100:.2f}"
    dirty.at[20, "quantity"] = "999"
    result = engine.heal(dirty, DAY, RATES)
    row = result.orders[result.orders["order_id"] == dirty.at[10, "order_id"]].iloc[0]
    assert abs(float(row["unit_price"]) - true_price) < 0.02
    held = result.quarantined[result.quarantined["order_id"] == dirty.at[20, "order_id"]]
    assert held["rejected_stage"].iloc[0] == "pending_review"


def test_imputation_confidence_drives_policy(engine, products):
    dirty = clean_day(products)
    dirty.loc[[5, 6], "unit_price"] = np.nan        # predictable from catalogue -> auto
    dirty.loc[[7], "quantity"] = np.nan             # random per order -> review
    dirty.loc[[8], "payment_method"] = np.nan       # random, non-critical -> 'unknown'
    result = engine.heal(dirty, DAY, RATES)
    log = pd.DataFrame(result.repairs).set_index(["row_no", "column_name"])
    assert log.loc[(6, "unit_price"), "decision"] == "auto_applied"
    assert log.loc[(8, "quantity"), "decision"] == "pending_review"
    assert log.loc[(9, "payment_method"), "new_value"] == "unknown"


def test_reviewer_decisions_apply_on_rerun(engine, products):
    dirty = clean_day(products)
    dirty.loc[[7], "quantity"] = np.nan
    dirty.loc[[30], "quantity"] = "999"
    first = engine.heal(dirty, DAY, RATES)
    assert first.summary["rows_pending"] == 2
    pending = engine.store.pending(DAY).set_index("order_id")
    engine.store.decide([int(pending.loc[dirty.at[7, "order_id"], "id"])], "approved")
    engine.store.decide([int(pending.loc[dirty.at[30, "order_id"], "id"])], "rejected")
    second = engine.heal(dirty, DAY, RATES)
    assert dirty.at[7, "order_id"] in set(second.orders["order_id"])
    rejected = second.quarantined.set_index("order_id").loc[dirty.at[30, "order_id"]]
    assert rejected["rejected_stage"] == "heal" and "rejected" in rejected["reject_reason"]


def test_approved_quantity_cap_is_kept(engine, products):
    """A cap a person approved must reach the output, not be undone by the double-check."""
    dirty = clean_day(products)
    dirty.at[20, "quantity"] = "999"
    engine.heal(dirty, DAY, RATES)
    pending = engine.store.pending(DAY)
    engine.store.decide(pending["id"].tolist(), "approved")
    second = engine.heal(dirty, DAY, RATES)
    kept = second.orders[second.orders["order_id"] == dirty.at[20, "order_id"]]
    assert len(kept) == 1
    assert str(kept["quantity"].iloc[0]) == str(pending["proposed_value"].iloc[0])


def test_schema_mapping_review_then_learned(engine, products):
    dirty = clean_day(products).rename(columns={"unit_price": "price", "customer_id": "client_ref"})
    with pytest.raises(NeedsReviewError):
        engine.heal(dirty, DAY, RATES)
    pending = engine.store.pending(DAY)
    assert list(pending["issue_type"]) == [SCHEMA_DRIFT] and pending["column_name"].iloc[0] == "customer_id"
    engine.store.decide(pending["id"].tolist(), "approved")

    result = engine.heal(dirty, DAY, RATES)
    assert result.summary["rows_out"] == len(dirty)
    # learned: a different day with the same rename is mapped without review
    later = clean_day(products, "2026-10-07").rename(columns={"unit_price": "price", "customer_id": "client_ref"})
    assert engine.heal(later, "2026-10-07", RATES).summary["rows_out"] == len(later)


def test_unmatchable_schema_fails(engine, products):
    with pytest.raises(SchemaValidationError):
        engine.heal(clean_day(products).drop(columns=["status"]), DAY, RATES)


def test_verification_rolls_back_bad_repairs(engine, products, monkeypatch):
    dirty = clean_day(products)
    dirty.loc[[1, 2, 3, 4, 5, 6], "unit_price"] = np.nan

    real_impute = engine_module.impute

    def broken_impute(df, col, rows, *args, **kwargs):
        result = real_impute(df, col, rows, *args, **kwargs)
        if col == "unit_price":
            result.values[:] = "999999.00"           # a faulty model that is "confident"
            result.confidence[:] = 0.99
        return result
    monkeypatch.setattr(engine_module, "impute", broken_impute)

    result = engine.heal(dirty, DAY, RATES)
    rolled = [r for r in result.repairs if r["decision"] == "rolled_back"]
    assert len(rolled) == 6
    assert set(dirty.loc[[1, 2, 3, 4, 5, 6], "order_id"]) <= set(result.quarantined["order_id"])
    assert detect_issues(result.orders, engine.list_prices, RATES).empty


# ---- baseline & evaluation ---------------------------------------------------------

def test_baseline_fails_on_schema_drift_and_damages_drifted_prices(products):
    clean = clean_day(products)
    with pytest.raises(SchemaValidationError):
        rule_based_clean(clean.rename(columns={"quantity": "qty"}))
    drifted, truth = scenario_price_drift(clean, None)
    assert score_against_truth(rule_based_clean(drifted), truth)["wrong_cells"] > 0


def test_evaluation_separates_unknown_from_wrong(products):
    truth = clean_day(products).head(10)
    out = truth.copy()
    out.loc[0, "payment_method"] = "unknown"
    out.loc[1, "country"] = "Mars"
    score = score_against_truth(out, truth)
    assert score["unknown_cells"] == 1 and score["wrong_cells"] == 1


# ---- pipeline integration ----------------------------------------------------------

def test_pipeline_pauses_for_review_and_resumes(generated):
    path = generated["paths"]["raw_orders_dir"] / "orders_2026-09-01.csv"
    raw = pd.read_csv(path, dtype=str)
    raw.rename(columns={"customer_id": "client_ref"}).to_csv(path, index=False)
    pipeline = build_pipeline(generated, sleep=lambda s: None)

    result = pipeline.run("2026-09-01", generated)
    assert result.status == "needs_review"
    assert result.task_status["load_warehouse"] == "upstream_failed"

    store = HealingStore(generated["paths"]["metadata_db"])
    store.decide(store.pending()["id"].tolist(), "approved")
    assert pipeline.run("2026-09-01", generated).status == "success"


@pytest.mark.skipif(os.environ.get("RUN_SPARK_TESTS") != "1", reason="set RUN_SPARK_TESTS=1 (needs Java, ~30s)")
def test_spark_features_match_pandas(generated):
    from pipeline.healing.spark_features import batch_features_spark, load_orders, spark_session
    files = sorted(generated["paths"]["raw_orders_dir"].glob("*.csv"))
    expected = pd.DataFrame([{"batch_date": f.stem.split("_")[1],
                              **batch_features(pd.read_csv(f, dtype=str), RATES)} for f in files])
    spark = spark_session("autoheal-test")
    try:
        got = batch_features_spark(load_orders(spark, files), RATES)
    finally:
        spark.stop()
    pd.testing.assert_frame_equal(got.reset_index(drop=True), expected, check_dtype=False, atol=1e-6)
