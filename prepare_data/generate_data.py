"""Generate synthetic source data.

    python prepare_data/generate_data.py --start 2026-09-01 --days 30
"""
import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.config import load_config
from pipeline.datagen import generate


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic e-commerce source data")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 9, 1), help="first day (YYYY-MM-DD)")
    parser.add_argument("--days", type=int, default=30, help="number of days to generate")
    args = parser.parse_args()

    config = load_config()
    files = generate(config, args.start, args.days)
    print(f"Products DB : {config['paths']['products_db']}")
    print(f"Order files : {len(files)} files in {config['paths']['raw_orders_dir']}")


if __name__ == "__main__":
    main()
