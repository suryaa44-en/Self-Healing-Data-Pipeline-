"""Make a Power BI dashboard for any CSV file. The questions and charts are chosen by a local AI.

    read the CSV  ->  find out what each column is  ->  AI chooses questions and charts (ai_questions.py)
                  ->  write the Power BI files (dashboard.py)
"""
import json
import re
import warnings

import pandas as pd

from pipeline.ai_questions import choose_charts, readable
from pipeline.dashboard import write_dashboard, write_json

FORMULAS = {"sum": "SUM", "average": "AVERAGE", "highest": "MAX", "lowest": "MIN"}
MEASURE_NAMES = {"sum": "Total", "average": "Average", "highest": "Highest", "lowest": "Lowest"}


# ---- read the data ---------------------------------------------------------------------------------

def simple_names(names):
    """Column names with only letters, digits and _ . Power BI formulas can not handle every sign."""
    result = []
    used = set()
    for name in names:
        name = re.sub(r"\W+", "_", str(name)).strip("_") or "column"
        new_name = name
        number = 2
        while new_name.lower() in used:           # Power BI sees "Age" and "age" as the same name
            new_name = f"{name}_{number}"
            number += 1
        used.add(new_name.lower())
        result.append(new_name)
    return result


def read_dates(values):
    """Read text as dates. Tries month first and day first, and keeps the one that fits more values."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        month_first = pd.to_datetime(values, errors="coerce")
        day_first = pd.to_datetime(values, errors="coerce", dayfirst=True)
    return day_first if day_first.notna().sum() > month_first.notna().sum() else month_first


def find_type(values):
    """Returns (type, converted values). A type is used when at least 95% of the values fit it."""
    filled = values.dropna()
    first = filled.head(1000)
    if filled.empty or first.str.contains(r"\d").mean() < 0.9:     # hardly any digits: it can only be text
        return "text", values
    enough = 0.95 * len(filled)

    if not filled.str.match(r"0\d").any():        # 00123 is a code, not a number
        numbers = pd.to_numeric(values.str.replace(r"[,$€£₹%\s]", "", regex=True), errors="coerce")
        if numbers.notna().sum() >= enough:
            if (numbers.dropna() % 1 == 0).all():
                return "whole", numbers.astype("Int64")
            return "decimal", numbers
    # looks like 2026-10-01, 1/10/2026 or Oct 1, 2026
    if first.str.match(r"\d{1,4}[-/. ]|[A-Za-z]{3,9} \d{1,2},? \d{4}").mean() >= 0.95:
        dates = read_dates(values)
        if dates.notna().sum() >= enough:
            return "date", dates.dt.strftime("%Y-%m-%d")
    return "text", values


def read_rows(csv_file, skip_columns=(), only_rows=None):
    """Read the CSV as text. only_rows: {column: value}, keep only the rows with this value."""
    try:
        data = pd.read_csv(csv_file, dtype=str, encoding="utf-8-sig")
    except UnicodeDecodeError:
        data = pd.read_csv(csv_file, dtype=str, encoding="cp1252")
    for column, value in (only_rows or {}).items():
        data = data[data[column] == value]
    data = data.drop(columns=list(skip_columns), errors="ignore").dropna(how="all").reset_index(drop=True)
    return data


def read_dataset(csv_file, skip_columns=(), only_rows=None):
    """Returns (data, {column: type})."""
    data = read_rows(csv_file, skip_columns, only_rows)
    data.columns = simple_names(data.columns)
    if data.empty:
        raise ValueError(f"{csv_file} has no rows")
    types = {}
    for column in data.columns:
        types[column], data[column] = find_type(data[column].str.strip())
    return data, types


# ---- turn the chosen charts into a dashboard design ------------------------------------------------

def make_measure(chart):
    """Returns (name, (table, formula, number format))."""
    if chart["calculation"] == "count":
        return "Number of records", ("records", "COUNTROWS('records')", "#,0")
    column = chart["number_column"]
    name = MEASURE_NAMES[chart["calculation"]] + " " + readable(column)
    return name, ("records", f"{FORMULAS[chart['calculation']]}('records'[{column}])", "#,0.##")


def make_pages(title, charts):
    """Cards in the top row, then two charts per row. Four charts per page."""
    cards = []
    others = []
    for chart in sorted(charts, key=lambda c: c["chart"] != "line"):       # lines first
        measure, _ = make_measure(chart)
        if chart["chart"] == "card":
            cards.append({"type": "card", "values": [measure]})
            continue
        visual = {"type": chart["chart"], "question": f"{chart['question']} ({measure})"}
        group = f"records[{chart['group_by']}]"
        if chart["chart"] == "table":
            visual["values"] = [group, measure]
        else:
            visual["by"] = group
            visual["values"] = [measure]
        others.append(visual)

    pages = {}
    for start in range(0, max(len(others), 1), 4):
        rows = []
        if start == 0 and cards:
            rows.append((112, cards))
        for i in range(start, min(start + 4, len(others)), 2):
            rows.append((252, others[i:i + 2]))
        pages[title if start == 0 else f"{title} ({start // 4 + 1})"] = rows
    return pages


def build_ai_dashboard(csv_file, title, folder, settings, skip_columns=(), only_rows=None):
    """Make the dashboard in `folder`. Returns (file to open, charts shown, suggestions thrown out)."""
    data, types = read_dataset(csv_file, skip_columns, only_rows)
    charts, thrown_out = choose_charts(title, data, types, settings)
    for chart in charts:
        group = chart["group_by"]
        if chart["chart"] in ["bar", "table"]:        # class 1, 2, 3 are names here, not measurements
            types[group] = "text"
            data[group] = data[group].astype("string").fillna("(missing)")

    folder.mkdir(parents=True, exist_ok=True)
    data.to_csv(folder / "records.csv", index=False)
    write_json(folder / "choices.json", {"dataset": str(csv_file), "shown": charts, "thrown_out": thrown_out})
    measures = dict(make_measure(chart) for chart in charts)
    design = {"name": "Dashboard", "tables": {"records": types}, "measures": measures,
              "pages": make_pages(title, charts), "colours": {}}
    return write_dashboard(folder, folder, design), charts, thrown_out


# ---- pipeline step ---------------------------------------------------------------------------------

def update_sales_ai_dashboard(config):
    """The AI dashboard is an extra: when it fails, say so, but never stop the pipeline."""
    try:
        make_or_renew(config)
    except Exception as error:
        print(f"AI dashboard not updated (the pipeline goes on): {error}")


def make_or_renew(config):
    """Keep the AI dashboard of the clean sales up to date. The AI chooses the charts once, when there are
    enough days. After that only the data is renewed, so the dashboard does not change every day."""
    settings = config.get("ai_dashboard", {})
    orders = config["paths"]["powerbi_dir"] / "fact_orders.csv"
    if not settings.get("auto_build", False) or not orders.exists():
        return
    folder = config["paths"]["ai_dashboard_dir"] / "clean_sales"
    choose_rows = {"skip_columns": settings["skip_columns"], "only_rows": settings["only_rows"]}
    if (folder / "Dashboard.pbip").exists():
        read_rows(orders, **choose_rows).to_csv(folder / "records.csv", index=False)
    elif pd.read_csv(orders, usecols=["order_date"])["order_date"].nunique() >= settings["min_days"]:
        build_ai_dashboard(orders, "Clean sales", folder, config["ollama"], **choose_rows)
