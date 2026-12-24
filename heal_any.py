"""AutoHeal for any table: one command from a damaged file to a clean file and a dashboard.

    python heal_any.py patients.csv                          CSV, TSV, Excel, JSON or Parquet
    python heal_any.py my_folder                             every table file in the folder
    python heal_any.py march.csv --like february.csv         also recognise renamed columns
    python heal_any.py patients.csv --no-dashboard           only clean

Results are in data/anydata/<name of the file>:
    clean.csv        the repaired table
    repairs.csv      everything that was found, why, and what was done
    to_review.csv    questions. Type in the column your_answer: yes, no, or the right value.
                     Save it and run the same command again.
The dashboard is in dashboard/ai/<name of the file>.
"""
import argparse
from pathlib import Path

from pipeline.ai_dashboard import build_ai_dashboard
from pipeline.anydata.files import FILE_TYPES
from pipeline.anydata.run import heal_file
from pipeline.config import load_config


def find_files(paths):
    files = []
    for path in paths:
        if path.is_dir():
            files += [f for f in sorted(path.iterdir()) if f.suffix.lower() in FILE_TYPES]
        elif path.exists():
            files.append(path)
        else:
            raise SystemExit(f"File not found: {path}")
    if not files:
        raise SystemExit("No table files found")
    return files


def show(summary, repairs, folder):
    print(f"\n{summary['file']}: {summary['rows_in']:,} rows, {len(summary['columns'])} columns")
    print("  Columns: " + ", ".join(f"{name} ({kind})" for name, kind in summary["columns"].items()))
    print(f"  Rows without problems: {summary['quality_before']}% -> {summary['quality_after']}%")
    if len(repairs):
        table = repairs.groupby(["problem", "decision"]).size().unstack(fill_value=0)
        print("  " + table.to_string().replace("\n", "\n  "))
    else:
        print("  No problems found")
    if summary["decisions"].get("ask"):
        print(f"  {summary['decisions']['ask']} question(s) for you: {folder / 'to_review.csv'}")
    print(f"  Clean table: {folder / 'clean.csv'}")


def main():
    parser = argparse.ArgumentParser(description="Repair any table file")
    parser.add_argument("paths", nargs="+", type=Path, help="files or folders")
    parser.add_argument("--like", type=Path, help="an earlier good file of the same kind, to recognise renamed columns")
    parser.add_argument("--no-dashboard", action="store_true")
    args = parser.parse_args()

    config = load_config()
    failed = 0
    for file in find_files(args.paths):
        folder = config["paths"]["anydata_dir"] / file.stem
        try:
            summary, repairs = heal_file(file, folder, config["healing"]["auto_apply_confidence"], args.like)
        except PermissionError as error:
            print(f"\n{file.name}: close {Path(error.filename).name} first (is it open in Excel?)")
            failed += 1
            continue
        except ValueError as error:                  # not a table: say why, and go on with the next file
            print(f"\n{file.name}: {error}")
            failed += 1
            continue
        show(summary, repairs, folder)
        if args.no_dashboard:
            continue
        print("  Making the dashboard (the AI can take a few minutes the first time)...")
        try:
            title = file.stem.replace("_", " ").replace("-", " ").capitalize()
            dashboard, charts, _ = build_ai_dashboard(folder / "clean.csv", title,
                                                      config["paths"]["ai_dashboard_dir"] / file.stem, config["ollama"])
            print(f"  Dashboard with {len(charts)} charts: {dashboard}")
        except Exception as error:                   # the dashboard is an extra: the clean table is already saved
            print(f"  No dashboard: {error}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
