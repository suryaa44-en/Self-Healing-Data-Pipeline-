"""Damage any table on purpose, and keep the answer key. Also: the "normal cleaning" we compare with."""
import numpy as np
import pandas as pd

from pipeline.anydata.columns import is_empty, learn, number_text, read_number

SHARES = {"Missing value": 0.03, "Wrong format": 0.03, "Typing mistake": 0.01, "Extreme value": 0.01}
COPIES = 0.02


def write_differently(column, text, rng):
    """The same value, written in another way. Returns None when that is not possible."""
    if column.type == "number":
        number, _ = read_number(text)
        return str(rng.choice([f"${number:,.2f}", number_text(number) + " units", number_text(number) + "€"]))
    if column.type == "date":
        date = column.read_dates(pd.Series([text])).iloc[0]
        if pd.isna(date):
            return None
        return date.strftime("%d/%m/%Y %H:%M:%S" if "%H" in column.date_format else "%d/%m/%Y")
    changed = text.upper() if text != text.upper() else text.lower()
    return changed if changed != text else None


def mistype(text, rng):
    """Two letters swapped, or one letter lost."""
    i = int(rng.integers(1, len(text) - 1))
    if rng.random() < 0.5 and text[i] != text[i + 1]:
        return text[:i] + text[i + 1] + text[i] + text[i + 2:]
    return text[:i] + text[i + 1:]


def damage(clean, seed):
    """Returns (damaged table, answer key). Every row gets one fault at most. Row numbers stay the same;
    copies are added at the end."""
    rng = np.random.default_rng(seed)
    columns = {name: c for name, c in learn(clean).items() if c.type in ["number", "date", "category"]}
    dirty = clean.copy()
    key = []
    rows = list(rng.permutation(len(clean)))
    for fault, share in SHARES.items():
        for _ in range(round(share * len(clean))):
            row = rows.pop()
            names = [n for n, c in columns.items() if not is_empty(clean.loc[[row], n]).iloc[0]]
            if fault == "Typing mistake":
                names = [n for n in names if columns[n].type == "category" and len(clean.at[row, n]) >= 5
                         and clean.at[row, n].isalpha()]
            if fault == "Extreme value":
                names = [n for n in names if columns[n].type == "number" and columns[n].range is not None
                         and read_number(clean.at[row, n])[0] != 0]
            if not names:
                continue
            name = str(rng.choice(names))
            old = clean.at[row, name]
            if fault == "Missing value":
                new = ""
            elif fault == "Wrong format":
                new = write_differently(columns[name], old, rng)
            elif fault == "Typing mistake":
                new = mistype(old, rng)
            else:
                new = number_text(read_number(old)[0] * 100)
            if new is None:
                continue
            dirty.at[row, name] = new
            key.append({"row": row, "column": name, "fault": fault, "truth": old})
    copies = dirty.loc[rng.choice(len(dirty), round(COPIES * len(dirty)), replace=False)]
    dirty = pd.concat([dirty, copies], ignore_index=True)
    for row in range(len(clean), len(dirty)):
        key.append({"row": row, "column": "(entire row)", "fault": "Duplicate row", "truth": "remove"})
    return dirty, pd.DataFrame(key)


def normal_cleaning(dirty, columns):
    """Fixed rules: drop copies, unreadable -> empty, fill with the average or most common value, clip at 1.5 IQR."""
    table = dirty.drop_duplicates().copy()
    for name, column in columns.items():
        if column.type == "number":
            numbers = pd.to_numeric(table[name], errors="coerce")
            numbers = numbers.fillna(numbers.mean())
            q1, q3 = numbers.quantile([0.25, 0.75])
            table[name] = [number_text(n) for n in numbers.clip(q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1))]
        elif column.type == "date":
            table[name] = table[name].where(column.read_dates(table[name]).notna(), "")
        elif column.type == "category":
            table[name] = table[name].mask(is_empty(table[name]))
            table[name] = table[name].fillna(table[name].mode().iloc[0])
    return table
