"""Find out what each column is and what looks normal in it. Learned from the data, not written by hand."""
import re

import numpy as np
import pandas as pd

EMPTY_WORDS = ["", "na", "n/a", "nan", "null", "-", "--", "?"]
PLAIN_NUMBER = r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?"
# a number with something around it: $1,200   Rs.45   3 pcs   70kg   12,5
WRITTEN_NUMBER = re.compile(r"([+-]?)\s*(?:Rs\.?|USD|INR|EUR|GBP|[$€£₹])?\s*([+-]?)([\d.,]*\d)\s*([A-Za-z%°/$€£₹]{0,12})\.?", re.I)
MULTIPLIERS = ["k", "m", "mn", "bn", "lakh", "cr"]           # 12k is 12,000: too risky to change alone

DATE_FORMATS = ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d",
                "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y", "%d.%m.%Y", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M",
                "%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%d/%m/%y", "%m/%d/%y",
                "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y"]
ENOUGH = 0.85               # a column is a number / date column when this share of the values fits
FENCE = 3.0                 # further than 3 x IQR from the middle half is extreme (Tukey's "far out")
MIN_FOR_RANGE = 30


def is_empty(values):
    return values.str.strip().str.lower().isin(EMPTY_WORDS)


def read_number(text):
    """Returns (number, unit), or (None, "") when it is not a number."""
    if re.fullmatch(PLAIN_NUMBER, text):
        return float(text), ""
    match = WRITTEN_NUMBER.fullmatch(text)
    if match is None:
        return None, ""
    digits = match[3]
    if re.fullmatch(r"\d{1,3}(,\d{2,3})*,\d{3}(\.\d+)?", digits):       # 1,234.50 or 1,23,456
        digits = digits.replace(",", "")
    elif re.fullmatch(r"\d+(\.\d{3})*,\d{1,2}", digits):                # 12,5 or 1.234,50
        digits = digits.replace(".", "").replace(",", ".")
    try:
        number = float(digits)
    except ValueError:                       # 1.2.3
        return None, ""
    if "-" in match[1] + match[2]:
        number = -number
    return number, match[4].lower()


def number_text(number):
    if float(number).is_integer() and abs(number) < 1e15:
        return str(int(number))
    return repr(round(float(number), 6))


def fits_date(values, date_format):
    return pd.to_datetime(values, format=date_format, errors="coerce")


def normal_range(numbers):
    """Lowest and highest normal value, or None when there is too little data to say.

    Money and rainfall have many small values and a few big ones. These are measured on a log scale,
    and without the zeros, because a big value is not strange there."""
    numbers = numbers.dropna()
    typical = numbers[numbers.between(*numbers.quantile([0.02, 0.98]))]    # a few errors must not decide the scale
    use_log = (typical >= 0).all() and typical.skew() > 1
    many_zeros = (numbers == 0).mean() > 0.25
    sample = numbers[numbers > 0] if use_log else numbers[numbers != 0] if many_zeros else numbers
    if len(sample) < MIN_FOR_RANGE or sample.nunique() < 5:
        return None
    scaled = np.log(sample) if use_log else sample
    q1, q3 = scaled.quantile([0.25, 0.75])
    if q1 == q3:
        return None
    low, high = q1 - FENCE * (q3 - q1), q3 + FENCE * (q3 - q1)
    if use_log:
        low, high = np.exp(low), np.exp(high)
    if (numbers == 0).any():
        low = min(low, 0)
    return float(low), float(high)


class Column:
    """What AutoHeal learned about one column."""

    def __init__(self, name, values):
        self.name = name
        self.type = "text"
        self.unit = ""
        self.date_format = None
        self.day_first = None         # True: 03/04 is the 3rd of April. None: the data does not tell
        self.range = None
        self.few_values = False
        filled = values[~is_empty(values)].str.strip()
        self.filled = len(filled) / max(len(values), 1)
        self.unique = filled.nunique() / max(len(filled), 1)
        if filled.empty:
            self.type = "empty"
        elif not (self.learn_number(filled) or self.learn_date(filled)):
            self.learn_text(filled)

    def learn_number(self, filled):
        if filled.str.fullmatch(r"0\d+").mean() > 0.02:          # 00123 is a code
            return False
        parsed = [read_number(text) for text in filled]
        numbers = pd.Series([number for number, _ in parsed], index=filled.index, dtype=float)
        if numbers.notna().mean() < ENOUGH:
            return False
        units = pd.Series([unit for _, unit in parsed])
        self.unit = units.mode().iloc[0]
        whole = (numbers.dropna() % 1 == 0).mean() > 0.95
        if whole and self.unique > 0.98 and (re.search(r"(^|[^a-z])(id|no|number|code|index)$", self.name.lower())
                                             or numbers.diff().eq(1).mean() > 0.8):
            self.type = "id"
            return True
        self.type = "number"
        self.whole = whole
        self.few_values = numbers.value_counts(normalize=True).head(10).sum() > 0.97
        self.range = normal_range(numbers)
        return True

    def learn_date(self, filled):
        if filled.str.contains(r"\d").mean() < ENOUGH:
            return False
        fits = {f: fits_date(filled, f).notna() for f in DATE_FORMATS}
        if pd.DataFrame(fits).any(axis=1).mean() < ENOUGH:
            return False
        self.type = "date"
        self.date_format = max(DATE_FORMATS, key=lambda f: fits[f].sum())
        # dates such as 25/03 can only be read one way: they show which way this column is written
        parts = filled.str.extract(r"^(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}").dropna().astype(int)
        day_first, month_first = (parts[0] > 12).sum(), (parts[1] > 12).sum()
        if day_first >= 3 and month_first == 0:
            self.day_first = True
        elif month_first >= 3 and day_first == 0:
            self.day_first = False
        return True

    def learn_text(self, filled):
        lower = filled.str.lower()
        if len(filled) / lower.nunique() >= 5:                   # every value comes back 5 times on average
            self.type = "category"
            spellings = pd.DataFrame({"lower": lower, "text": filled}).value_counts().reset_index()
            best = spellings.drop_duplicates("lower")            # the most common way to write each value
            self.spelling = dict(zip(best["lower"], best["text"]))
            self.counts = lower.value_counts().to_dict()
        elif self.unique > 0.95 and not filled.str.contains(" ").any():
            self.type = "id"

    def read_dates(self, values):
        return fits_date(values, self.date_format)


def learn(table):
    return {name: Column(name, table[name]) for name in table.columns}
