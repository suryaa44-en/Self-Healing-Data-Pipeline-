"""Human review of repairs AutoHeal was not sure about.

    python review.py list [--date 2026-10-02]
    python review.py approve 12 13 14        # approve by id
    python review.py approve --all --date 2026-10-02
    python review.py reject 15

After a decision, the affected days are run through the pipeline again straight away,
so the warehouse and Power BI show the decision without any extra command.
Approving a renamed column also teaches AutoHeal the new name for future days.
Add --config config/uci_small.yaml for the real data.
"""
import argparse

import pandas as pd

from pipeline.config import DEFAULT_CONFIG, load_config
from pipeline.dag import build_pipeline
from pipeline.healing.store import HealingStore
from pipeline.logging_utils import setup_logging


def main():
    parser = argparse.ArgumentParser(description="Review repairs that AutoHeal was not confident about")
    parser.add_argument("action", choices=["list", "approve", "reject"])
    parser.add_argument("ids", nargs="*", type=int)
    parser.add_argument("--all", action="store_true", help="apply to every pending item (use with --date)")
    parser.add_argument("--date", help="batch date filter")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="settings file (default: config/pipeline.yaml)")
    args = parser.parse_args()

    config = load_config(args.config)
    store = HealingStore(config["paths"]["metadata_db"])
    pending = store.pending(args.date)
    if args.action == "list":
        if pending.empty:
            print("Nothing waiting for review.")
            return
        pd.set_option("display.width", 200, "display.max_colwidth", 60)
        cols = ["id", "batch_date", "order_id", "column_name", "issue_type", "original_value", "proposed_value",
                "confidence", "diagnosis"]
        print(pending[cols].to_string(index=False))
        return

    if args.all:
        ids = pending["id"].tolist()
    else:
        ids = args.ids
    if not ids:
        raise SystemExit("Give review ids, or --all")
    if args.action == "approve":
        status = "approved"
    else:
        status = "rejected"
    n = store.decide(ids, status)
    print(f"{n} item(s) {status}.")

    # re-run the affected days so the decision reaches the warehouse and Power BI
    days = sorted(set(pending.loc[pending["id"].isin(ids), "batch_date"]))
    setup_logging(config["paths"]["log_dir"])
    pipeline = build_pipeline(config)
    for day in days:
        result = pipeline.run(day, config)
        print(f"  re-ran {day}: {result.status}")


if __name__ == "__main__":
    main()
