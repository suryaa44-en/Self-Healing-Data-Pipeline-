"""Test AutoHeal for any table: damage clean datasets on purpose, repair them, and count what was right.

    python experiments/evaluate_anydata.py insurance.csv weather.csv                  10 different damages per dataset
    python experiments/evaluate_anydata.py *.csv --seeds 20 --save anydata_results    also save the tables in data/evaluation

The answer key is known, because we made the damage. "as received" in the results is the undamaged file.
"""
import argparse
import glob
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so Python finds the project's own code

from pipeline.anydata.columns import is_empty, learn, read_number
from pipeline.anydata.faults import damage, normal_cleaning
from pipeline.anydata.files import read_table
from pipeline.anydata.healer import WHOLE_ROW, Healer
from pipeline.config import load_config

MAX_ROWS = 5000


def is_same(value, truth, column, guessed=False):
    """Is the value right? A guessed number may be 10% off, as in the shop evaluation."""
    if value == truth:
        return True
    if column.type == "number":
        a, b = read_number(value)[0], read_number(truth)[0]
        if a is None or b is None:
            return False
        allowed = 0.10 * abs(b) if guessed and not column.few_values else 1e-6 * max(1.0, abs(b))
        return abs(a - b) <= allowed
    return False


def outcome(fault, table, repairs, columns):
    """What happened to one injected fault."""
    row, name = fault["row"], fault["column"]
    if name == WHOLE_ROW:
        if row not in table.index:
            return "fixed"
        return "asked" if (row, name, "ask") in repairs else "missed"
    if row not in table.index:
        return "row removed"
    value = table.at[row, name]
    if (row, name, "ask") in repairs:
        return "asked"
    if value == "":
        return "left empty"
    if is_same(value, fault["truth"], columns[name], guessed=True):
        return "fixed"
    if (row, name, "fixed") in repairs:
        return "wrong"
    return "missed"


def wrong_values(table, clean, columns, waiting=()):
    """Cells of the original rows that are filled in, but not with the true value.
    waiting: cells that are marked for a person, so nobody is fooled by them."""
    count = 0
    rows = table.index[table.index < len(clean)]
    for name, column in columns.items():
        a, b = table.loc[rows, name], clean.loc[rows, name]
        for row in rows[(a != b) & (a != "") & ~is_empty(b)]:
            if (row, name) not in waiting:
                count += not is_same(a[row], b[row], column, guessed=True)
    return count


def evaluate(job):
    file, seed = job
    clean = read_table(file).apply(lambda values: values.str.strip())
    if len(clean) > MAX_ROWS:
        clean = clean.sample(MAX_ROWS, random_state=seed).sort_index().reset_index(drop=True)
    clean = clean.drop_duplicates().reset_index(drop=True)       # else we can not tell our copies from old ones
    columns = learn(clean)
    dirty, key = damage(clean, seed)
    table, repairs = Healer(dirty).run()

    done = {(row - 1, name, decision) for row, name, decision in zip(repairs["row"], repairs["column"], repairs["decision"])}
    key["outcome"] = [outcome(fault, table, done, columns) for fault in key.to_dict("records")]
    injected = set(zip(key["row"], key["column"]))
    touched = [(r["row"] - 1, r["column"]) for r in repairs.to_dict("records") if r["decision"] == "ask"]
    copies_of = set(key.loc[key["column"] == WHOLE_ROW, "row"])
    needless = sum(cell not in injected and cell[0] not in copies_of for cell in touched)
    normal = normal_cleaning(dirty, columns)
    key.insert(0, "dataset", Path(file).stem)
    key.insert(1, "seed", seed)
    # wrong_autoheal: wrong values that nobody is warned about. Values with a question are counted in `questions`.
    totals = {"dataset": Path(file).stem, "seed": seed, "rows": len(clean), "columns": len(columns),
              "faults": len(key), "fixes": int((repairs["decision"] == "fixed").sum()),
              "wrong_autoheal": wrong_values(table, clean, columns, set(touched)),
              "wrong_normal": wrong_values(normal, clean, columns),
              "questions": len(touched), "needless_questions": needless}
    return key, totals


def main():
    parser = argparse.ArgumentParser(description="Test AutoHeal on any datasets")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--save", help="name for the result files in data/evaluation")
    args = parser.parse_args()
    files = [name for pattern in args.files for name in sorted(glob.glob(pattern))]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(evaluate, [(file, seed) for file in files for seed in range(args.seeds)]))
    faults = pd.concat([key for key, _ in results], ignore_index=True)
    totals = pd.DataFrame([t for _, t in results])

    by_fault = pd.crosstab(faults["fault"], faults["outcome"], normalize="index").mul(100).round(1)
    by_fault.insert(0, "injected", faults["fault"].value_counts())
    by_dataset = pd.crosstab(faults["dataset"], faults["outcome"], normalize="index").mul(100).round(1)
    sums = totals.groupby("dataset").agg(rows=("rows", "first"), columns=("columns", "first"), tests=("seed", "size"),
                                         faults=("faults", "sum"), wrong_autoheal=("wrong_autoheal", "mean"),
                                         wrong_normal=("wrong_normal", "mean"), questions=("questions", "mean"),
                                         needless_questions=("needless_questions", "mean")).round(1)
    by_dataset = sums.join(by_dataset)
    pd.set_option("display.width", 220, "display.max_columns", 30)
    print("Per kind of fault (%)\n", by_fault, "\n\nPer dataset (wrong values and questions: average per test)\n", by_dataset)
    print("\nAll faults together (%):", faults["outcome"].value_counts(normalize=True).mul(100).round(1).to_dict())
    print(f"Wrong values per test, without a warning: AutoHeal {totals['wrong_autoheal'].mean():.1f}, normal cleaning "
          f"{totals['wrong_normal'].mean():.1f}")
    if args.save:
        folder = load_config()["paths"]["evaluation_dir"]
        by_fault.to_csv(folder / f"{args.save}_by_fault.csv")
        by_dataset.to_csv(folder / f"{args.save}_by_dataset.csv")
        faults.to_csv(folder / f"{args.save}_faults.csv", index=False)
        totals.to_csv(folder / f"{args.save}_runs.csv", index=False)
    return faults, totals


if __name__ == "__main__":
    main()
