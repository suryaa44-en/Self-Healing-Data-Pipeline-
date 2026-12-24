"""Profile historical batches and train the batch anomaly detector.

    python prepare_data/build_baseline.py --start 2026-09-01 --end 2026-09-30 --engine spark
    python prepare_data/build_baseline.py --start 2026-09-01 --end 2026-09-30 --engine pandas

The Spark engine profiles every day in one distributed job (the big-data path);
the pandas engine computes the same features one file at a time.
"""
import argparse
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.config import load_config
from pipeline.healing.detection import BatchAnomalyModel
from pipeline.healing.features import batch_features
from pipeline.healing.store import HealingStore


def history_files(config, start, end):
    files, day = [], start
    while day <= end:
        path = config["paths"]["raw_orders_dir"] / f"orders_{day.isoformat()}.csv"
        if path.exists():
            files.append(path)
        day += timedelta(days=1)
    return files


def profile_pandas(files, rates):
    rows = []
    for f in files:
        row = {"batch_date": f.stem.split("_")[1]}
        row.update(batch_features(pd.read_csv(f, dtype=str), rates))
        rows.append(row)
    return pd.DataFrame(rows)


def count_false_alarms(model, features):
    count = 0
    for row in features.to_dict("records"):
        if model.score(row, row["batch_date"])["is_anomaly"]:
            count += 1
    return count


def profile_spark(files, rates):
    from pipeline.healing.spark_features import batch_features_spark, load_orders, spark_session
    spark = spark_session("autoheal-baseline")
    try:
        return batch_features_spark(load_orders(spark, files), rates)
    finally:
        spark.stop()


def build(config, start, end, engine):
    files = history_files(config, start, end)
    if len(files) < 10:
        raise SystemExit(f"Need at least 10 days of history, found {len(files)}")
    rates = config["default_rates"]
    if engine == "spark":
        features = profile_spark(files, rates)
    else:
        features = profile_pandas(files, rates)
    model = BatchAnomalyModel.fit(features, config.get("calendar"))
    model.trained_until = end.isoformat()   # lets the pipeline know when to retrain next
    model.save(config["paths"]["anomaly_model"])
    HealingStore(config["paths"]["metadata_db"]).save_history_features(features)
    return features, model


def main():
    parser = argparse.ArgumentParser(description="Train the batch anomaly detector on historical batches")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--engine", choices=["spark", "pandas"], default="spark")
    args = parser.parse_args()

    config = load_config()
    t0 = time.perf_counter()
    features, model = build(config, args.start, args.end, args.engine)
    print(f"Profiled {len(features)} batches with {args.engine} in {time.perf_counter() - t0:.1f}s")
    print(features.describe().loc[["mean", "min", "max"]].round(4).to_string())
    false_alarms = count_false_alarms(model, features)
    print(f"Isolation Forest trained; anomaly threshold = {model.threshold:.4f}")
    print(f"False alarms on the {len(features)} normal history days: {false_alarms}")
    print(f"Model saved to {config['paths']['anomaly_model']}")


if __name__ == "__main__":
    main()
