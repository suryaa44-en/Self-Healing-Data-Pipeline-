"""Make a Power BI dashboard for any CSV file. A local AI (Ollama) chooses the questions and charts.

    python ai_dashboard.py mydata.csv             make it
    python ai_dashboard.py mydata.csv --open      make it and open it in Power BI Desktop

It is saved in dashboard/ai/<name of the file>. An older one with the same name is replaced.
"""
import argparse
import os
from pathlib import Path

from pipeline.ai_dashboard import build_ai_dashboard
from pipeline.config import load_config


def main():
    parser = argparse.ArgumentParser(description="Make a dashboard for any CSV file with a local AI")
    parser.add_argument("csv", type=Path, help="the dataset")
    parser.add_argument("--open", action="store_true", help="open it in Power BI Desktop (Windows)")
    args = parser.parse_args()
    if not args.csv.exists():
        raise SystemExit(f"File not found: {args.csv}")

    config = load_config()
    title = args.csv.stem.replace("_", " ").replace("-", " ").capitalize()
    folder = config["paths"]["ai_dashboard_dir"] / args.csv.stem
    print("Reading the data and asking the AI (this can take a minute)...")
    file, charts, thrown_out = build_ai_dashboard(args.csv, title, folder, config["ollama"])

    print("\nQuestions and charts:")
    for chart in charts:
        print(f"  [{chart['chosen_by']:<5}] {chart['chart']:<5} {chart['question']}")
    if thrown_out:
        print("\nThrown out by our checks:")
        for chart in thrown_out:
            print(f"  {chart['chart']:<5} {chart['question']}  -> {chart['problem']}")
    print(f"\nDashboard written: {file}")
    if args.open:
        os.startfile(file)
    print("In Power BI: press Refresh to load the data.")


if __name__ == "__main__":
    main()
