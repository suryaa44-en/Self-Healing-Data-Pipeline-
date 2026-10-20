"""Run the pipeline for one day or a range of days (backfill).

    python run_pipeline.py --date 2026-09-01
    python run_pipeline.py --start 2026-09-01 --end 2026-09-30
"""
import argparse
import sys
from datetime import date, timedelta

from pipeline.config import load_config
from pipeline.dag import build_pipeline
from pipeline.logging_utils import setup_logging


def main():
    parser = argparse.ArgumentParser(description="Run the e-commerce sales pipeline")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--date", type=date.fromisoformat, help="single batch date (YYYY-MM-DD)")
    group.add_argument("--start", type=date.fromisoformat, help="first batch date of a backfill")
    parser.add_argument("--end", type=date.fromisoformat, help="last batch date of a backfill (inclusive)")
    args = parser.parse_args()

    start = args.date or args.start
    end = args.date or args.end or args.start
    config = load_config()
    setup_logging(config["paths"]["log_dir"])
    pipeline = build_pipeline(config)

    results = []
    day = start
    while day <= end:
        results.append(pipeline.run(day.isoformat(), config))
        day += timedelta(days=1)

    print("\nRun summary")
    print(f"{'batch_date':<12} {'status':<8} {'duration':>9}  error")
    for r in results:
        print(f"{r.batch_date:<12} {r.status:<8} {r.duration_s:>8.2f}s  {r.error or ''}")
    sys.exit(0 if all(r.status == "success" for r in results) else 1)


if __name__ == "__main__":
    main()
