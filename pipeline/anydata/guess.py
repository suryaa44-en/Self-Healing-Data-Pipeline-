"""Fill missing values in any table, and measure how good the guesses are.

The same idea as in the shop version: hide 25% of the known values, let every method guess them, and count
how many guesses were right. The best method fills the gaps, and its score becomes the confidence.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor

TOLERANCE = 0.10          # a guessed number within 10% of the true number counts as right
MIN_KNOWN = 40
MAX_LEARN = 3000          # rows used to test and learn: enough for a good guess, and still fast
MAX_CATEGORIES = 30


def make_features(typed, columns, target):
    """The other columns as numbers, so the random forest can use them."""
    parts = []
    for name, column in columns.items():
        if name == target:
            continue
        if column.type == "number":
            parts.append(typed[name].fillna(typed[name].median()).rename(name))
        elif column.type == "category" and typed[name].nunique() <= MAX_CATEGORIES:
            parts.append(pd.get_dummies(typed[name].fillna("missing"), prefix=name, dtype=float))
        elif column.type == "date":
            parts.append(typed[name].dt.dayofyear.fillna(0).rename(name))
    if not parts:
        return None
    return pd.concat(parts, axis=1).fillna(0.0)


def is_right(column, guesses, truth):
    if column.type == "number" and not column.few_values:
        return (guesses - truth).abs() <= TOLERANCE * truth.abs()
    if column.type == "number":
        return guesses.round(6) == truth.round(6)
    return guesses == truth


def simple_guess(values):
    """The middle value for numbers, the most common value for the rest."""
    if pd.api.types.is_numeric_dtype(values) and values.nunique() > 10:
        return values.median()
    return values.mode().iloc[0]


def guess(method, known, rows, typed, features):
    """Learn from `known` (a Series) and guess for `rows`. Returns (guesses, probability per row)."""
    sure = pd.Series(1.0, index=rows)
    if method == "most common":
        return pd.Series([simple_guess(known)] * len(rows), index=rows), sure

    if method == "neighbours":                    # the rows are in time order: look just before and after
        line = known.sort_index()
        before = line.reindex(rows, method="ffill")
        after = line.reindex(rows, method="bfill")
        return (before.fillna(after) + after.fillna(before)) / 2, sure

    if method.startswith("same "):                # the usual value of the rows with the same species, city, ...
        group = typed[method[len("same "):]]
        groups = known.groupby(group.loc[known.index])
        guesses = group.loc[rows].map(groups.agg(simple_guess))
        if not pd.api.types.is_numeric_dtype(known):
            sure = group.loc[rows].map(groups.agg(lambda v: v.value_counts(normalize=True).iloc[0])).fillna(0.0)
        return guesses, sure.where(guesses.notna(), 0.0).astype(float)

    numeric = pd.api.types.is_numeric_dtype(known)
    if numeric and known.nunique() > 10:
        model = RandomForestRegressor(n_estimators=60, random_state=0)
        model.fit(features.loc[known.index], known)
        return pd.Series(model.predict(features.loc[rows]), index=rows), sure
    model = RandomForestClassifier(n_estimators=60, random_state=0)
    model.fit(features.loc[known.index], known.astype(str))        # a few fixed numbers (0, 5.76, ...) are names here
    guesses = pd.Series(model.predict(features.loc[rows]), index=rows)
    sure = pd.Series(model.predict_proba(features.loc[rows]).max(axis=1), index=rows)
    return guesses.astype(float) if numeric else guesses, sure


def fill(name, rows, typed, columns, in_time_order):
    """Guess typed[name] for `rows`. Returns (guesses, confidence per row, method, its score)."""
    column = columns[name]
    known = typed[name].dropna()
    known = known.drop(index=rows, errors="ignore")
    if len(known) < MIN_KNOWN or known.nunique() < 2:
        return None, None, "too little data", 0.0
    if len(known) > MAX_LEARN:
        known = known.sample(MAX_LEARN, random_state=0)

    methods = ["most common"]
    if in_time_order and column.type == "number" and not column.few_values:
        methods.append("neighbours")
    for other, other_column in columns.items():
        few = other_column.type == "category" or (other_column.type == "number" and other_column.few_values)
        if other != name and few:
            methods.append("same " + other)
    features = make_features(typed, columns, name)
    if features is not None:
        methods.append("random forest")

    test = np.random.default_rng(0).random(len(known)) < 0.25
    best, best_score = None, -1.0
    for method in methods:
        guesses, _ = guess(method, known[~test], known.index[test], typed, features)
        score = float(is_right(column, guesses, known[test]).mean())
        if score > best_score:                    # on a tie the simpler method, earlier in the list, wins
            best, best_score = method, score

    guesses, sure = guess(best, known, rows, typed, features)
    if column.type == "number" and column.whole:
        guesses = guesses.round()
    return guesses, sure.clip(upper=best_score), best, best_score
