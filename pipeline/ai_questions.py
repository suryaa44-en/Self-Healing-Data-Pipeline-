"""Choose questions and charts for any dataset.

    1. describe   write a short summary of every column (the AI never sees the whole dataset)
    2. suggest    the AI suggests questions, and a chart for each
    3. check      throw out suggestions that make no sense, because an AI can be wrong
    4. fill up    if too few are left (or there is no AI), simple rules add some

The AI only chooses WHAT to show. Power BI does all the calculations.
"""
import pandas as pd

from pipeline import ollama

CHARTS = ["card", "line", "bar", "table"]
CALCULATIONS = ["count", "sum", "average", "highest", "lowest"]
MOST_BARS = 24           # more groups than this do not fit in a bar chart
CHARTS_WANTED = 8        # asked from the AI
MOST_CARDS = 4           # the top row of the page
LEAST_CARDS = 2          # rules fill up to this many cards ...
LEAST_CHARTS = 4         # ... and this many other charts, so the page is full

# Adding these up gives a meaningless number (the sum of everybody's age), so "sum" is refused.
NOT_ADDED_UP = ["age", "price", "rate", "percent", "pct", "ratio", "score", "rating", "temp", "temperature", "bmi",
                "average", "avg", "mean", "index", "class", "year", "speed", "wind", "height", "weight", "level"]


# ---- 1. describe the data --------------------------------------------------------------------------

def column_role(name, values, column_type):
    """What a column can be used for: time, number, group, or unused (IDs and free text)."""
    different = values.nunique()
    words = name.lower().split("_")
    if different < 2:
        return "unused"                                       # every row says the same
    if column_type == "date":
        return "time"
    if column_type == "text":
        return "group" if different <= 100 else "unused"
    if column_type == "whole":
        if words[-1] in ["id", "no", "code", "key"] or name.lower() == "index":
            return "unused"
        if "year" in words and values.min() >= 1000 and values.max() <= 2200:
            return "time"
        if different == len(values) and (values.diff().dropna() == 1).all():
            return "unused"                                   # 1, 2, 3, 4 ... is only a row number
        if different <= 5 or words[-1] in ["hour", "weekday", "month", "quarter"]:
            return "group"                                    # small codes such as class 1, 2, 3
    return "number"


def describe(data, types):
    """Returns {column: (role, one line of text about it)}."""
    columns = {}
    for name in types:
        values = data[name].dropna()
        role = column_role(name, values, types[name])
        if role == "time":
            text = f"dates, from {values.min()} to {values.max()}"
        elif role == "group":
            examples = ", ".join(str(v)[:30] for v in values.value_counts().index[:5])
            text = f"groups, {values.nunique()} different values, for example: {examples}"
        elif role == "number":
            text = f"numbers, from {values.min():g} to {values.max():g}, average {values.mean():g}"
        else:
            text = "not useful for charts"
        columns[name] = (role, text)
    return columns


def columns_with_role(columns, *roles):
    return [name for name in columns if columns[name][0] in roles]


# ---- 2. ask the AI ---------------------------------------------------------------------------------

def write_prompt(title, row_count, columns):
    lines = []
    for name in columns:
        if columns[name][0] != "unused":
            lines.append(f"- {name}: {columns[name][1]}")
    return f"""You are a data analyst. You plan a dashboard for the dataset "{title}". Every row is one record.
It has {row_count} rows and these columns:
{chr(10).join(lines)}

Write the {CHARTS_WANTED} most useful questions a manager would ask about this data, each with one chart.
Start with 3 cards. All questions must be different.

Choose the chart by the kind of question:
- card: one single number for all the data. group_by is "none".
- line: how something changes over time. group_by is a column with dates.
- bar: which group is bigger. group_by is a column with groups, at most {MOST_BARS} different values.
- table: the same as bar, for groups with more than {MOST_BARS} different values.

Choose the calculation:
- count: how many rows. number_column is "none".
- sum: total amount, only for things that can be added up, such as sales. Never for age, price or temperature.
- average, highest, lowest: of a column with numbers.

The question must ask exactly what the calculation gives, in short and simple English.
"""


def answer_format(columns):
    """The form the AI must fill in. It can only use column names that exist."""
    one_chart = {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "chart": {"type": "string", "enum": CHARTS},
            "calculation": {"type": "string", "enum": CALCULATIONS},
            "number_column": {"type": "string", "enum": ["none"] + columns_with_role(columns, "number")},
            "group_by": {"type": "string", "enum": ["none"] + columns_with_role(columns, "time", "group")}},
        "required": ["question", "chart", "calculation", "number_column", "group_by"]}
    return {"type": "object", "required": ["charts"],
            "properties": {"charts": {"type": "array", "minItems": CHARTS_WANTED, "maxItems": CHARTS_WANTED,
                                      "items": one_chart}}}


# ---- 3. check the answers --------------------------------------------------------------------------

def problem_with(suggestion, columns, data):
    """Why a suggestion can not be used, or None if it is fine."""
    chart = suggestion.get("chart")
    calculation = suggestion.get("calculation")
    number = suggestion.get("number_column")
    group = suggestion.get("group_by")

    if not str(suggestion.get("question", "")).strip():
        return "there is no question"
    if chart not in CHARTS or calculation not in CALCULATIONS:
        return "unknown chart or calculation"
    if calculation == "count":
        if number != "none":
            return "counting rows does not need a number column"
    elif number not in columns_with_role(columns, "number"):
        return f"'{number}' is not a column with numbers"
    if calculation == "sum":
        for word in number.lower().split("_"):
            if word in NOT_ADDED_UP:
                return f"adding up '{number}' has no meaning"

    if chart == "card":
        if group != "none":
            return "a card shows one number, not groups"
    elif chart == "line":
        if group not in columns_with_role(columns, "time"):
            return "a line needs a column with dates"
        if data[group].nunique() < 3:
            return "a line needs at least 3 dates"
    else:
        if group not in columns_with_role(columns, "group"):
            return f"a {chart} needs a column with groups"
        if chart == "bar" and data[group].nunique() > MOST_BARS:
            return f"too many groups for a bar chart ({data[group].nunique()})"
    return None


def what_it_shows(suggestion):
    """Two suggestions that show the same thing are doubles, even when the question is worded differently."""
    return suggestion["calculation"], suggestion["number_column"], suggestion["group_by"]


# ---- 4. simple rules -------------------------------------------------------------------------------

def suggestion(question, chart, calculation, number_column="none", group_by="none"):
    return {"question": question, "chart": chart, "calculation": calculation, "number_column": number_column,
            "group_by": group_by}


def rule_suggestions(columns, data):
    """Safe questions that fit every dataset, made without AI."""
    numbers = columns_with_role(columns, "number")
    if len(numbers) > 2:
        numbers = [numbers[-1], numbers[0]]       # the last column is often the result people care about
    groups = [name for name in columns_with_role(columns, "group") if data[name].nunique() <= MOST_BARS]
    found = [suggestion("How many records are there?", "card", "count")]
    for number in numbers:
        found.append(suggestion(f"What is the average {readable(number)}?", "card", "average", number))
    for time in columns_with_role(columns, "time")[:1]:
        for number in numbers:
            found.append(suggestion(f"How does the average {readable(number)} change over time?", "line", "average",
                                    number, time))
        found.append(suggestion("How does the number of records change over time?", "line", "count", "none", time))
    for number in numbers:
        for group in groups[:3]:
            found.append(suggestion(f"What is the average {readable(number)} for each {readable(group)}?", "bar",
                                    "average", number, group))
    for group in groups:
        found.append(suggestion(f"How many records are there for each {readable(group)}?", "bar", "count", "none", group))
    return found


def readable(column):
    return column.replace("_", " ")


# ---- all steps together ----------------------------------------------------------------------------

def choose_charts(title, data, types, settings):
    """Returns (charts to show, suggestions thrown out). Each one says who chose it: AI or rules."""
    columns = describe(data, types)
    answer = ollama.ask(write_prompt(title, len(data), columns), answer_format(columns), settings)

    candidates = []
    if answer is not None:
        for item in answer.get("charts", []):
            candidates.append({**item, "chosen_by": "AI"})
    for item in rule_suggestions(columns, data):
        candidates.append({**item, "chosen_by": "rules"})

    chosen = []
    cards = 0
    charts = 0
    thrown_out = []
    seen = set()
    for item in candidates:
        is_card = item["chart"] == "card"
        if item["chosen_by"] == "rules" and (cards >= LEAST_CARDS if is_card else charts >= LEAST_CHARTS):
            continue
        problem = problem_with(item, columns, data)
        if problem is None and what_it_shows(item) in seen:
            problem = "it shows the same as another chart"
        if problem is None and is_card and cards == MOST_CARDS:
            problem = "the page has enough cards"
        if problem is None:
            seen.add(what_it_shows(item))
            chosen.append(item)
            if is_card:
                cards += 1
            else:
                charts += 1
        elif item["chosen_by"] == "AI":
            thrown_out.append({**item, "problem": problem})
    return chosen, thrown_out
