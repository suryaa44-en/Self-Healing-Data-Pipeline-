"""Heal one file and save everything: the clean table, the list of repairs and the questions for a person."""
import hashlib
import json
from pathlib import Path

import pandas as pd

from pipeline.anydata import columns as cols
from pipeline.anydata.files import read_table
from pipeline.anydata.healer import RENAMED, Healer, match_columns

ANSWER = "your_answer"
ASKED = ["ask", "fixed by a person", "kept by a person"]


def load_answers(folder, fingerprint):
    """The answers a person typed in to_review.csv. Only used for exactly the same file,
    because the row numbers mean something else in another one."""
    summary, review = folder / "summary.json", folder / "to_review.csv"
    if not summary.exists() or not review.exists():
        return {}
    if json.loads(summary.read_text(encoding="utf-8"))["fingerprint"] != fingerprint:
        return {}
    try:
        table = read_table(review)
    except ValueError:                       # no questions last time
        return {}
    answers = {}
    for item in table.to_dict("records"):
        if item[ANSWER].strip():
            answers[(int(item["row"]), item["column"], item["problem"])] = item[ANSWER].strip()
    return answers


def rename_columns(table, earlier_file, threshold, answers):
    """Give renamed columns their earlier name back. Returns (table, repairs)."""
    repairs, names = [], {}
    for new, old, confidence in match_columns(table, read_table(earlier_file), threshold):
        answer = answers.get((0, new, RENAMED), "").lower()
        decision = "fixed" if confidence >= threshold else "ask"
        if answer:
            decision = "kept by a person" if answer == "no" else "fixed by a person"
        if decision.startswith("fixed"):
            names[new] = old
        repairs.append({"row": 0, "column": new, "problem": RENAMED, "cause": "looks like a column of the earlier file",
                        "old_value": new, "new_value": old, "confidence": confidence, "decision": decision})
    return table.rename(columns=names), repairs


def quality(table):
    """Share of the rows without an empty cell or a problem that the rules can see (0 to 100)."""
    check = Healer(table, threshold=2)               # nothing reaches confidence 2, so it only looks
    check.remove_duplicates()
    check.fix_formats()
    check.check_extremes()
    bad = {row for row, _ in check.asked}
    for name in table.columns:
        bad.update(table.index[cols.is_empty(table[name])])
    return round(100 * (1 - len(bad) / len(table)), 1)


def heal_file(file, folder, threshold=0.8, earlier_file=None):
    """Returns (summary, table of repairs). The input file itself is never changed."""
    file, folder = Path(file), Path(folder)
    fingerprint = hashlib.sha256(file.read_bytes()).hexdigest()
    answers = load_answers(folder, fingerprint)
    raw = read_table(file)
    table, renamed = raw, []
    if earlier_file:
        table, renamed = rename_columns(raw, earlier_file, threshold, answers)

    healer = Healer(table, threshold, answers)
    clean, repairs = healer.run()
    if renamed:
        repairs = pd.concat([pd.DataFrame(renamed), repairs], ignore_index=True)

    counts = repairs["decision"].value_counts().to_dict()
    summary = {"file": file.name, "fingerprint": fingerprint, "rows_in": len(raw), "rows_out": len(clean),
               "columns": {name: column.type for name, column in healer.columns.items()},
               "quality_before": quality(raw), "quality_after": quality(clean),
               "problems": len(repairs), "decisions": counts}
    folder.mkdir(parents=True, exist_ok=True)
    clean.to_csv(folder / "clean.csv", index=False, encoding="utf-8-sig")
    repairs.to_csv(folder / "repairs.csv", index=False, encoding="utf-8-sig")
    review = repairs[repairs["decision"].isin(ASKED)].copy()
    review[ANSWER] = [answers.get(key, "") for key in zip(review["row"], review["column"], review["problem"])]
    review.drop(columns="decision").to_csv(folder / "to_review.csv", index=False, encoding="utf-8-sig")
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary, repairs
