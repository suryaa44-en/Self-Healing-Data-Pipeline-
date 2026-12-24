"""Pipeline step: keep the "bad day" detector up to date by itself.

Every run already saves 8 numbers that describe that day (batch_features table).
This step uses those saved numbers to retrain the detector once a week, so nobody
has to run prepare_data/build_baseline.py by hand. Days the detector flagged as bad are left
out, so a bad day never teaches it that bad is normal.

Settings (config file, "learning" section):
    auto_retrain: true          switch the step on / off
    retrain_every_days: 7       how often to retrain
    history_days: 180           how many past days to learn from
    min_days: 14                do nothing until there are this many good days
"""
from datetime import date, timedelta

from pipeline.healing.detection import BatchAnomalyModel
from pipeline.healing.store import HealingStore

# newest saved numbers for each day in the window, skipping days flagged as bad
GOOD_DAYS_SQL = """
SELECT * FROM batch_features
WHERE rowid IN (SELECT MAX(rowid) FROM batch_features WHERE batch_date > ? AND batch_date <= ? GROUP BY batch_date)
  AND (is_anomaly IS NULL OR is_anomaly = 0)
ORDER BY batch_date
"""


def days_between(first, second):
    return (date.fromisoformat(second) - date.fromisoformat(first)).days


def update_anomaly_model(ctx):
    settings = ctx.config.get("learning", {})
    if not settings.get("auto_retrain", True):
        ctx.record(skipped="switched off")
        return None

    path = ctx.config["paths"]["anomaly_model"]
    model = BatchAnomalyModel.load(path)
    if model is not None:
        trained_until = getattr(model, "trained_until", None)   # older saved models don't have it
        if trained_until is not None:
            age = days_between(trained_until, ctx.batch_date)
            if age < settings.get("retrain_every_days", 7):
                ctx.record(skipped="model is recent", trained_until=trained_until)
                return None

    # window: the last `history_days` days up to and including today
    window = settings.get("history_days", 180)
    first = (date.fromisoformat(ctx.batch_date) - timedelta(days=window)).isoformat()
    history = HealingStore(ctx.config["paths"]["metadata_db"]).query(GOOD_DAYS_SQL, (first, ctx.batch_date))
    if len(history) < settings.get("min_days", 14):
        ctx.record(skipped="not enough good days yet", good_days=len(history))
        return None

    model = BatchAnomalyModel.fit(history, ctx.config.get("calendar"))
    model.trained_until = ctx.batch_date
    model.save(path)
    ctx.record(retrained=True, good_days=len(history))
    return len(history)
