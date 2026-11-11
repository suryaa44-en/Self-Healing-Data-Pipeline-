"""ML imputation that measures its own accuracy.

For each column we try several ways of guessing a missing value. Each way is
tested on rows where we already know the answer (we hide 25% of them, guess,
and count how many guesses were right). The best way fills the real gaps, and
its accuracy becomes the confidence of the repair.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor

from pipeline.quality import is_valid_format

NUMERIC = ["unit_price", "quantity"]
FEATURE_COLUMNS = ["product_id", "currency", "country", "status", "payment_method"]
PRICE_TOLERANCE = 0.10      # a guessed price within 10% of the true price counts as correct
TYPICAL_DISCOUNT = 0.975    # middle of the 0.90-1.05 price factor seen in the data
MIN_KNOWN = 20


class Imputation:
    """Result of imputing one column."""

    def __init__(self, values, confidence, method, holdout_scores):
        self.values = values                  # guessed value per row
        self.confidence = confidence          # confidence per row (0 to 1)
        self.method = method                  # name of the method that won
        self.holdout_scores = holdout_scores  # accuracy of every method tried


def count_hits(col, guesses, truth):
    """True/False per row: was the guess right?"""
    guesses = np.asarray(guesses)
    truth = np.asarray(truth)
    if col == "unit_price":
        return np.abs(guesses.astype(float) - truth.astype(float)) <= PRICE_TOLERANCE * truth.astype(float)
    if col == "quantity":
        return np.round(guesses.astype(float)) == truth.astype(float)
    return guesses == truth


MAX_CATEGORIES = 50   # columns with more different values (like product_id) are left out of the
                      # random forest - they make it slow, and "group_by_product_id" already covers them


def make_features(df, col):
    """One-hot encode the other columns so the random forest can use them."""
    columns = []
    for c in FEATURE_COLUMNS:
        if c != col and c in df and df[c].nunique() <= MAX_CATEGORIES:
            columns.append(c)
    text = df[columns].astype(object).fillna("missing").astype(str)
    return pd.get_dummies(text, dtype=float)


def method_names(col, df):
    """The methods we try, in a fixed order (on a tie the first one wins)."""
    if col in NUMERIC:
        names = ["global_median", "random_forest"]
    else:
        names = ["global_mode", "random_forest"]
    if col == "unit_price":
        names.append("catalog_price")
    for g in FEATURE_COLUMNS:
        if g != col and g in df:
            names.append("group_by_" + g)
    return names


def guess(method, col, train, y, rows, list_prices, rates):
    """Learn from (train, y) and guess values for rows.
    Returns (guesses, probability per row). Probability is None for numbers."""
    numeric = col in NUMERIC

    if method == "global_median":
        return pd.Series(float(np.median(y)), index=rows.index), None

    if method == "global_mode":
        value = y.mode().iloc[0]
        share = float((y == value).mean())
        return pd.Series(value, index=rows.index), pd.Series(share, index=rows.index)

    if method == "catalog_price":
        estimate = rows["product_id"].map(list_prices) * rows["currency"].map(rates) * TYPICAL_DISCOUNT
        return estimate.fillna(float(np.median(y))), None

    if method.startswith("group_by_"):
        group_col = method[len("group_by_"):]
        if numeric:
            fallback, _ = guess("global_median", col, train, y, rows, list_prices, rates)
            medians = y.groupby(train[group_col]).median()
            return rows[group_col].map(medians).fillna(fallback), None
        fallback, fallback_share = guess("global_mode", col, train, y, rows, list_prices, rates)
        best_value = {}
        best_share = {}
        for key, values in y.groupby(train[group_col]):
            counts = values.value_counts(normalize=True)
            best_value[key] = counts.index[0]
            best_share[key] = counts.iloc[0]
        values = rows[group_col].map(best_value).fillna(fallback)
        shares = rows[group_col].map(best_share).fillna(fallback_share)
        return values, shares

    # random_forest
    X = make_features(train, col)
    if numeric:
        model = RandomForestRegressor(n_estimators=60, random_state=0)
    else:
        model = RandomForestClassifier(n_estimators=60, random_state=0)
    model.fit(X, y)
    X_rows = make_features(rows, col).reindex(columns=X.columns, fill_value=0.0)
    values = pd.Series(model.predict(X_rows), index=rows.index)
    if numeric:
        return values, None
    probability = pd.Series(model.predict_proba(X_rows).max(axis=1), index=rows.index)
    return values, probability


def impute(df, col, fill_rows, list_prices, rates, seed=42):
    """Fill df[col] at fill_rows. Returns an Imputation."""
    known_mask = is_valid_format(df[col], col) & ~df.index.isin(fill_rows)
    known = df[known_mask]
    if col in NUMERIC:
        y = pd.to_numeric(known[col])
    else:
        y = known[col].astype(str)
    rows = df.loc[fill_rows]

    if len(known) < MIN_KNOWN:
        return Imputation(pd.Series(np.nan, index=fill_rows), pd.Series(0.0, index=fill_rows),
                          "insufficient_data", {})

    # 1. test every method on known values we hide on purpose
    rng = np.random.default_rng(seed)
    test = rng.random(len(known)) < 0.25
    scores = {}
    for method in method_names(col, df):
        guesses, _ = guess(method, col, known[~test], y[~test], known[test], list_prices, rates)
        scores[method] = round(float(count_hits(col, guesses, y[test]).mean()), 4)

    # 2. pick the best method (first one wins on a tie)
    best = None
    for method in scores:
        if best is None or scores[method] > scores[best]:
            best = method

    # 3. guess the real gaps with the best method, learning from all known rows
    values, probability = guess(best, col, known, y, rows, list_prices, rates)
    if probability is None:
        confidence = pd.Series(scores[best], index=fill_rows)
    else:
        confidence = probability.clip(upper=scores[best])

    if col == "unit_price":
        values = values.astype(float).round(2).map("{:.2f}".format)
    elif col == "quantity":
        values = values.astype(float).round().astype(int).astype(str)
    return Imputation(values, confidence.astype(float).round(4), best, scores)
