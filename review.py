"""Human review of low-confidence repairs.

    python review.py list [--date 2026-10-02]
    python review.py approve 12 13 14        # approve by id
    python review.py approve --all --date 2026-10-02
    python review.py reject 15

Decisions apply the next time that batch runs:
    python run_pipeline.py --date 2026-10-02
Approving a schema mapping also teaches AutoHeal the alias for future batches.
"""
import argparse

import pandas as pd

from pipeline.config import load_config
from pipeline.healing.store import HealingStore


def main():
    parser = argparse.ArgumentParser(description="Review repairs that AutoHeal was not confident about")
    parser.add_argument("action", choices=["list", "approve", "reject"])
    parser.add_argument("ids", nargs="*", type=int)
    parser.add_argument("--all", action="store_true", help="apply to every pending item (use with --date)")
    parser.add_argument("--date", help="batch date filter")
    args = parser.parse_args()

    store = HealingStore(load_config()["paths"]["metadata_db"])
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

    ids = pending["id"].tolist() if args.all else args.ids
    if not ids:
        raise SystemExit("Give review ids, or --all")
    status = "approved" if args.action == "approve" else "rejected"
    n = store.decide(ids, status)
    print(f"{n} item(s) {status}. Re-run the affected batch(es) to apply: "
          + ", ".join(sorted(set(pending.loc[pending["id"].isin(ids), "batch_date"]))))


if __name__ == "__main__":
    main()
