"""Run the pipeline.

    python run_pipeline.py --date 2026-09-01                  one day
    python run_pipeline.py --start 2026-09-01 --end 2026-09-30 a range of days
    python run_pipeline.py --new                              every day that has a file but no successful run yet
    python run_pipeline.py --watch                            keep running: check for new files every minute

Add --config config/uci_small.yaml to use the real data instead.

Each run goes through every step by itself:
read → AutoHeal → clean → transform → save → update Power BI → retrain the detector (weekly)
"""
import argparse
import sys
import time
from datetime import date, timedelta

from pipeline.config import DEFAULT_CONFIG, load_config
from pipeline.dag import build_pipeline
from pipeline.logging_utils import setup_logging
from pipeline.metadata import MetadataStore


def days_in_range(start, end):
    days = []
    day = start
    while day <= end:
        days.append(day.isoformat())
        day += timedelta(days=1)
    return days


def new_days(config, skip):
    """Days that have an orders file but no finished run yet (success or waiting for review).

    `skip` holds days already tried in this session, so a broken file is not retried forever.
    """
    finished = set()
    runs = MetadataStore(config["paths"]["metadata_db"]).query(
        "SELECT DISTINCT batch_date FROM pipeline_runs WHERE status IN ('success', 'needs_review')")
    for d in runs["batch_date"]:
        finished.add(d)

    days = []
    for path in sorted(config["paths"]["raw_orders_dir"].glob("orders_*.csv")):
        day = path.stem.replace("orders_", "")
        if day not in finished and day not in skip:
            days.append(day)
    return days


def print_summary(results):
    print("\nRun summary")
    print(f"{'batch_date':<12} {'status':<13} {'duration':>9}  error")
    all_ok = True
    for r in results:
        print(f"{r.batch_date:<12} {r.status:<13} {r.duration_s:>8.2f}s  {r.error or ''}")
        if r.status != "success":
            all_ok = False
    return all_ok


def finish(results):
    """Print the summary and stop. Exit code 0 = every day succeeded, 1 = at least one did not."""
    if print_summary(results):
        sys.exit(0)
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Run the AutoHeal pipeline")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="settings file (default: config/pipeline.yaml)")
    parser.add_argument("--date", type=date.fromisoformat, help="run one day (YYYY-MM-DD)")
    parser.add_argument("--start", type=date.fromisoformat, help="first day of a range")
    parser.add_argument("--end", type=date.fromisoformat, help="last day of a range (included)")
    parser.add_argument("--new", action="store_true", help="run every day that has a file but has not been run")
    parser.add_argument("--watch", action="store_true", help="keep checking for new files (stop with Ctrl+C)")
    args = parser.parse_args()

    config = load_config(args.config)
    setup_logging(config["paths"]["log_dir"])
    pipeline = build_pipeline(config)

    # one day or a range: run it and stop
    if args.date or args.start:
        if args.date:
            start = args.date
            end = args.date
        else:
            start = args.start
            end = args.end or args.start
        results = []
        for day in days_in_range(start, end):
            results.append(pipeline.run(day, config))
        finish(results)

    if not (args.new or args.watch):
        raise SystemExit("Give --date, --start (and --end), --new or --watch")

    # --new: run what is waiting once.  --watch: keep doing that until Ctrl+C.
    wait = config.get("watch", {}).get("check_every_seconds", 60)
    tried = set()
    results = []
    try:
        while True:
            for day in new_days(config, tried):
                tried.add(day)
                results.append(pipeline.run(day, config))
            if not args.watch:
                break
            print(f"Waiting for new files in {config['paths']['raw_orders_dir']} (checking every {wait}s, Ctrl+C to stop)")
            time.sleep(wait)
    except KeyboardInterrupt:
        print("\nStopped.")

    if not results:
        print("Nothing new to run.")
        sys.exit(0)
    finish(results)


if __name__ == "__main__":
    main()
