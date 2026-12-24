"""Read any table file as text, so that nothing is changed before AutoHeal has looked at it."""
import csv
import json
from pathlib import Path

import pandas as pd

FILE_TYPES = [".csv", ".tsv", ".txt", ".xlsx", ".json", ".jsonl", ".parquet"]


def read_delimited(file):
    """CSV and similar files. Finds out by itself if the values are split by , ; tab or |"""
    for encoding in ["utf-8-sig", "cp1252"]:
        try:
            with open(file, encoding=encoding, newline="") as f:
                start = f.read(20000)
            try:
                separator = csv.Sniffer().sniff(start, delimiters=",;\t|").delimiter
            except csv.Error:                # only one column
                separator = ","
            return pd.read_csv(file, sep=separator, dtype=str, encoding=encoding, keep_default_na=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"{file} is not a text file")


def read_json(file):
    """A list of records, {"anything": [records]}, or one record per line."""
    text = Path(file).read_text(encoding="utf-8-sig")
    try:
        content = json.loads(text)
    except json.JSONDecodeError:
        content = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(content, dict):
        lists = [v for v in content.values() if isinstance(v, list)]
        content = lists[0] if lists else [content]
    return pd.json_normalize(content)        # {"address": {"city": ..}} becomes the column address.city


def to_text(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    if pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():      # 3.0 only because the column had empty cells
        return str(int(value))
    return str(value)


def read_table(file):
    """Returns the table with every value as text. Empty cells are ""."""
    file = Path(file)
    kind = file.suffix.lower()
    if kind not in FILE_TYPES:
        raise ValueError(f"{kind or 'This file'} is not supported. Use one of: {', '.join(FILE_TYPES)}")
    if kind == ".xlsx":
        table = pd.read_excel(file, dtype=object)            # the first sheet
    elif kind in [".json", ".jsonl"]:
        table = read_json(file)
    elif kind == ".parquet":
        table = pd.read_parquet(file)
    else:
        table = read_delimited(file)
    if table.empty:
        raise ValueError(f"{file} has no rows")

    table.columns = [str(name).strip() for name in table.columns]
    if table.columns.duplicated().any():
        raise ValueError("Two columns have the same name: " + ", ".join(table.columns[table.columns.duplicated()]))
    for name in table.columns:
        table[name] = [to_text(value) for value in table[name]]
    return table.reset_index(drop=True)
