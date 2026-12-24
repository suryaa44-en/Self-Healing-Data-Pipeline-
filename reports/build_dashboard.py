"""Build the Power BI dashboard from pipeline/dashboard_design.py.

    python reports/build_dashboard.py           # build it
    python reports/build_dashboard.py --open    # build it and open it in Power BI Desktop

The pipeline builds it by itself the first time. Run this after changing the design, or to add pages
that were left out. It starts from zero: changes made by hand inside Power BI are replaced.
Close the dashboard in Power BI before running this.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.config import load_config
from pipeline.dashboard import build_dashboard


def main():
    parser = argparse.ArgumentParser(description="Build the Power BI dashboard")
    parser.add_argument("--open", action="store_true", help="open it in Power BI Desktop (Windows)")
    args = parser.parse_args()

    file, left_out = build_dashboard(load_config())
    print(f"Dashboard written: {file}")
    for page in left_out:
        print(f"  page left out, its data does not exist yet: {page}")
    if args.open:
        os.startfile(file)
    print("In Power BI: press Refresh to load the data.")


if __name__ == "__main__":
    main()
