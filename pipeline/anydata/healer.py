"""AutoHeal for any table: find -> explain -> fix -> check again.

Every problem ends in one of three ways:
    fixed       the confidence is at least 0.8
    ask         a person decides (to_review.csv); until then the value stays as it was
    left empty  a missing value that nobody can know from this data
"""
from difflib import SequenceMatcher

import pandas as pd
from scipy.stats import ks_2samp

from pipeline.anydata import columns as cols
from pipeline.anydata.guess import fill

DUPLICATE, FORMAT, EXTREME, MISSING = "Duplicate row", "Wrong format", "Extreme value", "Missing value"
RENAMED, SAME_ID = "Renamed column", "Same ID twice"
WHOLE_ROW = "(entire row)"
SHIFTS = [10, 100, 1000, 0.1, 0.01, 0.001]


def one_letter_apart(a, b):
    """True when one letter was added, lost, changed or swapped. Digits do not count: room1 is not room2."""
    if abs(len(a) - len(b)) > 1:
        return False
    changes = [c for c in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if c[0] != "equal"]
    touched = "".join(a[c[1]:c[2]] + b[c[3]:c[4]] for c in changes)
    if any(sign.isdigit() for sign in touched):
        return False
    if len(changes) == 1:
        return max(changes[0][2] - changes[0][1], changes[0][4] - changes[0][3]) == 1
    differs = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
    return (len(a) == len(b) and len(differs) == 2 and differs[1] == differs[0] + 1
            and a[differs[0]] == b[differs[1]] and a[differs[1]] == b[differs[0]])


class Healer:
    def __init__(self, table, threshold=0.8, decisions=None):
        self.original = table
        self.table = table.apply(lambda values: values.str.strip())
        self.threshold = threshold
        self.decisions = decisions or {}         # {(row, column, problem): what the person answered}
        self.repairs = []
        self.asked = set()                       # cells that wait for a person: do not use or change them
        self.kept = set()                        # cells a person said are fine
        self.columns = cols.learn(self.table)

    # ---- small helpers -----------------------------------------------------------------------------

    def record(self, row, name, problem, cause, old, new, confidence, decision):
        self.repairs.append({"row": None if row is None else int(row) + 1, "column": name, "problem": problem,
                             "cause": cause, "old_value": old, "new_value": new,
                             "confidence": round(float(confidence), 2), "decision": decision})

    def propose(self, row, name, problem, cause, new, confidence):
        """Fix it, ask a person, or do what the person answered. Returns True when it was fixed."""
        old = "" if name == WHOLE_ROW else self.table.at[row, name]
        answer = self.decisions.get((int(row) + 1, name, problem), "").strip()
        decision = "fixed"
        if answer.lower() == "no":
            self.kept.add((row, name))
            self.record(row, name, problem, cause, old, old, confidence, "kept by a person")
            return False
        if answer:
            decision = "fixed by a person"
            if answer.lower() != "yes":
                new = answer                     # the person typed the right value
            self.kept.add((row, name))
        elif confidence < self.threshold:
            self.asked.add((row, name))
            self.record(row, name, problem, cause, old, new, confidence, "ask")
            return False
        if name != WHOLE_ROW:
            self.table.at[row, name] = new
        self.record(row, name, problem, cause, old, new, confidence, decision)
        return True

    def filled(self, name):
        """The filled cells of a column that nobody has a question about."""
        values = self.table[name]
        blocked = [row for row, column in self.asked if column == name]
        return values[~cols.is_empty(values)].drop(index=blocked, errors="ignore")

    # ---- step 1: duplicates ------------------------------------------------------------------------

    def remove_duplicates(self):
        """Two equal rows are a copy when rows are normally all different. In a table such as
        (age, sex, class) two real people can be equal, so then a person decides."""
        copies = self.table.index[self.table.duplicated()]
        has_key = any(c.unique >= 0.95 and c.filled >= 0.9 for c in self.columns.values())
        cause = "exact copy of an earlier row"
        if not has_key:
            cause += ", but no column tells the rows apart, so it can also be a real second one"
        removed = []
        for row in copies:
            if self.propose(row, WHOLE_ROW, DUPLICATE, cause, "remove", 1.0 if has_key else 0.5):
                removed.append(row)
        self.table = self.table.drop(index=removed)
        if removed:                              # learn again: copies made the IDs look less unique
            self.columns = cols.learn(self.table)

    def check_ids(self):
        for name, column in self.columns.items():
            if column.type != "id":
                continue
            values = self.filled(name)
            for row in values.index[values.duplicated()]:
                if (row, WHOLE_ROW) not in self.asked:
                    self.propose(row, name, SAME_ID, "this ID is already used by another row",
                                 self.table.at[row, name], 0.0)

    # ---- step 2: wrongly written values --------------------------------------------------------------

    def fix_formats(self):
        for name, column in self.columns.items():
            if column.type == "number":
                self.fix_numbers(name, column)
            elif column.type == "date":
                self.fix_dates(name, column)
            elif column.type == "category":
                self.fix_spelling(name, column)

    def fix_numbers(self, name, column):
        values = self.filled(name)
        for row, text in values[~values.str.fullmatch(cols.PLAIN_NUMBER)].items():
            number, unit = cols.read_number(text)
            if number is None:
                self.propose(row, name, FORMAT, "not a number; emptied, so it counts as missing", "", 1.0)
                continue
            cause, confidence = "number written with a sign, unit or comma", 0.95
            if unit in cols.MULTIPLIERS and unit != column.unit:
                cause, confidence = f"'{unit}' can mean a multiplication", 0.5
            elif unit and column.unit and unit != column.unit:
                cause, confidence = f"other unit than the rest of the column ('{column.unit}')", 0.5
            elif column.range and not column.range[0] <= number <= column.range[1]:
                cause, confidence = "without the sign, unit or comma the number is not normal here", 0.5
            self.propose(row, name, FORMAT, cause, cols.number_text(number), confidence)

    def fix_dates(self, name, column):
        values = self.filled(name)
        dates = column.read_dates(values)
        strange = dates.isna()
        dates = dates.dropna()
        for row, text in values[strange].items():
            found = {}
            for date_format in cols.DATE_FORMATS:
                date = cols.fits_date(pd.Series([text]), date_format).iloc[0]
                if pd.notna(date):
                    found.setdefault(date, date_format)
            if not found:
                self.propose(row, name, FORMAT, "not a date; emptied, so it counts as missing", "", 1.0)
                continue
            cause, confidence = "date written in another way than the rest", 0.95
            if len(found) > 1:
                found, cause, confidence = self.choose_date(row, column, found, dates)
            self.propose(row, name, FORMAT, cause, min(found).strftime(column.date_format), confidence)

    def choose_date(self, row, column, found, dates):
        """02/08 can be 2 August or 8 February. Look at the dates around it, or at the other dates like it."""
        if dates.is_monotonic_increasing:
            before, after = dates.loc[:row].tail(1), dates.loc[row:].head(1)
            fits = {d: f for d, f in found.items() if (before <= d).all() and (after >= d).all()}
            if len(fits) == 1:
                return fits, "day or month first? Only this date fits between its neighbours", 0.9
        if column.day_first is not None:
            fits = {d: f for d, f in found.items() if f.startswith("%d") == column.day_first}
            if len(fits) == 1:
                return fits, "day or month first? Chosen like the other dates in this column", 0.85
        return found, "day and month can be swapped", 0.4

    def fix_spelling(self, name, column):
        values = self.filled(name)
        for row, text in values.items():
            usual = column.spelling.get(text.lower(), text)
            if usual != text:
                self.propose(row, name, FORMAT, "capital letters differ from the rest", usual, 0.95)
        # a rare value that is one letter away from a common value is a typing mistake
        rare = [v for v, count in column.counts.items() if count <= max(2, 0.005 * len(values)) and len(v) >= 4]
        for value in rare:
            common = [v for v, count in column.counts.items() if count >= 20 * column.counts[value]
                      and one_letter_apart(value, v)]
            if not common:
                continue
            confidence = 0.9 if len(common) == 1 and len(value) >= 5 else 0.5
            for row in values.index[values.str.lower() == value]:
                self.propose(row, name, FORMAT, "one letter away from a common value: typing mistake",
                             column.spelling[common[0]], confidence)

    # ---- step 3: extreme values ----------------------------------------------------------------------

    def check_extremes(self):
        """An extreme value can be real, and the true value is not in the data. So a person always decides."""
        for name, column in self.columns.items():
            if column.type != "number" or column.range is None:
                continue
            low, high = column.range
            texts = self.filled(name)
            numbers = pd.to_numeric(texts, errors="coerce")
            q1, q3 = numbers.quantile([0.05, 0.95])                  # nearly all values lie between these
            wrong_sign = (numbers < 0) & (numbers < q1 - (q3 - q1) / 2)     # an age of -34, but not a cold day
            strange = (numbers < low) | (numbers > high) | wrong_sign
            for row in numbers.index[strange]:
                if (row, name) in self.kept:
                    continue
                number = numbers[row]
                new, cause, confidence = "", f"far outside the normal range ({low:.4g} to {high:.4g})", 0.3
                if number < 0 and q1 <= -number <= q3:
                    new, cause = cols.number_text(-number), "negative, but this column is normally not"
                    confidence = 0.6
                for shift in SHIFTS:
                    if number > 0 and new == "" and q1 <= number / shift <= q3:
                        new, cause, confidence = cols.number_text(number / shift), "the decimal point may have moved", 0.6
                self.propose(row, name, EXTREME, cause, new, confidence)

    # ---- step 4: missing values ----------------------------------------------------------------------

    def typed_table(self):
        """Numbers as numbers and dates as dates. Cells with a question count as unknown."""
        typed = {}
        for name, column in self.columns.items():
            values = self.filled(name)
            if column.type == "number":
                values = pd.to_numeric(values, errors="coerce")
            elif column.type == "date":
                values = column.read_dates(values)
            typed[name] = values.reindex(self.table.index)
        return pd.DataFrame(typed, index=self.table.index)

    def fill_missing(self):
        typed = self.typed_table()
        dates = [typed[name].dropna() for name, column in self.columns.items() if column.type == "date"]
        in_time_order = any(d.is_monotonic_increasing for d in dates)
        for name, column in self.columns.items():
            rows = self.table.index[cols.is_empty(self.table[name])]
            rows = [row for row in rows if (row, name) not in self.asked]
            if not rows:
                continue
            if column.type == "date":
                self.fill_dates(name, column, typed[name], rows)
                continue
            if column.type not in ["number", "category"]:
                for row in rows:
                    self.leave_empty(row, name, f"{column.type} column: can not be worked out from other columns")
                continue
            guesses, sure, method, score = fill(name, rows, typed, self.columns, in_time_order)
            for row in rows:
                if guesses is None or pd.isna(guesses[row]) or sure[row] < self.threshold:
                    confidence = 0.0 if guesses is None else sure[row]
                    cause = f"best method ({method}) is right for {score:.0%} of the known values"
                    if score >= self.threshold:
                        cause += ", but is not sure about this row"
                    self.leave_empty(row, name, cause, confidence)
                    continue
                new = cols.number_text(guesses[row]) if column.type == "number" else guesses[row]
                self.propose(row, name, MISSING, f"filled with method: {method}", new, sure[row])

    def leave_empty(self, row, name, cause, confidence=0.0):
        self.record(row, name, MISSING, cause, "", "", confidence, "left empty")

    def fill_dates(self, name, column, dates, rows):
        """One row per day (or hour): the missing date is exactly between its neighbours."""
        step = dates.diff().mode()
        for row in rows:
            before, after = dates.loc[:row].dropna().tail(1), dates.loc[row:].dropna().head(1)
            if len(step) and len(before) and len(after) and step[0] > pd.Timedelta(0) \
                    and after.iloc[0] - before.iloc[0] == 2 * step[0]:
                new = (before.iloc[0] + step[0]).strftime(column.date_format)
                self.propose(row, name, MISSING, "between the dates of its neighbours", new, 0.95)
            else:
                self.leave_empty(row, name, "date can not be worked out")

    # ---- step 5: check again -------------------------------------------------------------------------

    def check_again(self):
        """Look at every repaired cell once more. A repair that is still not normal is undone."""
        for repair in self.repairs:
            if repair["decision"] != "fixed" or repair["column"] == WHOLE_ROW or repair["new_value"] == "":
                continue
            row, name = repair["row"] - 1, repair["column"]
            column, value = self.columns[name], self.table.at[row, name]
            good = True
            if column.type == "number":
                number = pd.to_numeric(value, errors="coerce")
                good = pd.notna(number) and (column.range is None or column.range[0] <= number <= column.range[1])
            elif column.type == "date":
                good = column.read_dates(pd.Series([value])).notna().all()
            elif column.type == "category":
                good = value.lower() in column.counts
            if not good:
                self.table.at[row, name] = self.original.at[row, name]
                repair["decision"] = "undone"

    def run(self):
        """Returns (clean table, table of repairs)."""
        self.remove_duplicates()
        self.check_ids()
        self.fix_formats()
        self.check_extremes()
        self.fill_missing()
        self.check_again()
        names = ["row", "column", "problem", "cause", "old_value", "new_value", "confidence", "decision"]
        return self.table, pd.DataFrame(self.repairs, columns=names)


# ---- renamed columns ---------------------------------------------------------------------------------

def match_columns(table, earlier, threshold=0.8):
    """Compare with an earlier file of the same kind. Returns [(new name, earlier name, confidence)], best first."""
    missing = [c for c in earlier.columns if c not in table.columns]
    extra = [c for c in table.columns if c not in earlier.columns]
    now, before = cols.learn(table[extra]), cols.learn(earlier[missing])
    pairs = []
    for new in extra:
        for old in missing:
            name = SequenceMatcher(None, new.lower().replace("_", ""), old.lower().replace("_", "")).ratio()
            pairs.append((new, old, 0.4 * name + 0.6 * same_kind(now[new], before[old], table[new], earlier[old])))
    pairs.sort(key=lambda pair: -pair[2])
    matches, used = [], set()
    for new, old, confidence in pairs:
        if ("new", new) in used or ("old", old) in used:
            continue
        rivals = [p[2] for p in pairs if (p[0] == new) != (p[1] == old)]
        if any(confidence - rival < 0.05 for rival in rivals):
            confidence = min(confidence, 0.6)                # two columns fit about equally well
        used.update([("new", new), ("old", old)])
        matches.append((new, old, round(confidence, 2)))
    return matches


def same_kind(now, before, new_values, old_values):
    """How much the values of two columns look alike (0 to 1)."""
    if now.type != before.type:
        return 0.0
    if now.type == "category":
        known = set(before.counts)
        return float(new_values[~cols.is_empty(new_values)].str.strip().str.lower().isin(known).mean())
    if now.type == "number":
        a, b = (pd.to_numeric(v, errors="coerce").dropna() for v in (new_values, old_values))
        return float(1 - ks_2samp(a, b).statistic) if len(a) and len(b) else 0.0
    return 0.7                                               # same type, but nothing more to compare
