"""Export AutoHeal results as CSV tables for the Power BI dashboard, by hand.

The pipeline already does this as its last step after every run (update_powerbi),
so you only need this script to re-export without running the pipeline.

    python reports/export_powerbi.py
    python reports/export_powerbi.py --config config/uci_small.yaml      (real data)

See docs/guides/PowerBI_Dashboard_Guide.md for building the report.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.config import DEFAULT_CONFIG, load_config
from pipeline.powerbi import export_tables


def main():
    parser = argparse.ArgumentParser(description="Export AutoHeal results for Power BI")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="settings file (default: config/pipeline.yaml)")
    args = parser.parse_args()

    config = load_config(args.config)
    files = export_tables(config)
    print(f"Wrote {len(files)} tables to {config['paths']['powerbi_dir']}:")
    for f in files:
        rows = len(pd.read_csv(f))
        print(f"  {f.name:<26} {rows:>7} rows")


if __name__ == "__main__":
    main()
