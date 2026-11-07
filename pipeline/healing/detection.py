"""Detection beyond the cell rules in quality.py.

  * near-duplicates: the same order submitted twice a few seconds apart
  * schema drift: expected columns missing / unexpected columns present
  * batch anomalies: Isolation Forest + z-scores, trained on normal history
  * data drift: KS test and PSI against recent warehouse data
"""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import IsolationForest

from pipeline.healing.features import FEATURES
from pipeline.quality import is_valid_format
from pipeline.transformation import ORDER_COLUMNS

NEAR_DUP_FIELDS = ["customer_id", "quantity", "unit_price", "currency"]  # must agree where both have a value
CONFIRM_FIELDS = ["country", "payment_method"]  # must also match when the customer is unknown
Z_LIMIT = 4.0


# ---- near-duplicates -----------------------------------------------------------------

def is_near_duplicate(cur, prev):
    """cur and prev are dicts (one row each)."""
    for field in NEAR_DUP_FIELDS:
        a = cur[field]
        b = prev[field]
        if not pd.isna(a) and not pd.isna(b) and a != b:
            return False
    if pd.isna(cur["customer_id"]) or pd.isna(prev["customer_id"]):
        for field in CONFIRM_FIELDS:
            if pd.isna(cur[field]) or cur[field] != prev[field]:
                return False
    return cur["order_id"] != prev["order_id"]


def find_near_duplicates(df, window_seconds):
    """Orders that repeat an earlier order of the same product within the time window,
    under a new order_id. Returns a table: dup_index, original_index, gap_seconds."""
    valid_ts = df["order_timestamp"].where(is_valid_format(df["order_timestamp"], "order_timestamp"))
    ts = pd.to_datetime(valid_ts, errors="coerce")
    usable = df["product_id"].notna() & ts.notna()
    columns = ["product_id", "order_id"] + NEAR_DUP_FIELDS + CONFIRM_FIELDS
    work = df.loc[usable, columns].copy()
    work["ts"] = ts[usable]
    work = work.sort_values("ts", kind="stable")

    found = []
    for _, group in work.groupby("product_id", sort=False):     # one group per product
        rows = group.reset_index().to_dict("records")   # the "index" key holds the original row index
        for i in range(len(rows)):
            cur = rows[i]
            j = i - 1
            while j >= 0:
                prev = rows[j]
                gap = (cur["ts"] - prev["ts"]).total_seconds()
                if gap > window_seconds:
                    break
                if is_near_duplicate(cur, prev):
                    found.append({"dup_index": cur["index"], "original_index": prev["index"], "gap_seconds": gap})
                    break
                j = j - 1
    return pd.DataFrame(found, columns=["dup_index", "original_index", "gap_seconds"])


def schema_differences(df):
    missing = []
    for c in ORDER_COLUMNS:
        if c not in df.columns:
            missing.append(c)
    extra = []
    for c in df.columns:
        if c not in ORDER_COLUMNS:
            extra.append(c)
    return missing, extra


# ---- batch anomaly detection --------------------------------------------------------

class BatchAnomalyModel:
    """Two checks on batch features, trained on normal days:

      * Isolation Forest: an unusual combination of features. The threshold is the
        lowest score seen on normal days, so a batch must be stranger than any normal day.
      * z-score: one feature far outside its normal range (|z| >= 4).

    The spread used for z-scores is at least 5% of the mean (and at least 0.001), so a
    feature that hardly changes in history (like the duplicate rate) does not cause alarms.
    """

    def __init__(self, model, mean, spread, threshold, trained_on):
        self.model = model
        self.mean = mean
        self.spread = spread
        self.threshold = threshold
        self.trained_on = trained_on

    @staticmethod
    def fit(history, seed=42):
        X = history[FEATURES].astype(float)
        model = IsolationForest(n_estimators=300, random_state=seed)
        model.fit(X)
        scores = model.score_samples(X)
        mean = X.mean()
        floor = np.maximum(0.05 * mean.abs(), 1e-3)
        spread = np.maximum(X.std(ddof=0), floor)
        threshold = float(scores.min()) - 0.01
        return BatchAnomalyModel(model, mean, spread, threshold, len(X))

    def zscores(self, features):
        x = pd.Series(features)[FEATURES].astype(float)
        return ((x - self.mean) / self.spread).round(2)

    def score(self, features):
        x = pd.DataFrame([features])[FEATURES].astype(float)
        score = float(self.model.score_samples(x)[0])
        z = self.zscores(features)
        unusual = z[z.abs() >= Z_LIMIT].abs().sort_values(ascending=False)

        by_forest = score < self.threshold
        by_z = len(unusual) > 0
        detected_by = []
        if by_forest:
            detected_by.append("isolation_forest")
        if by_z:
            detected_by.append("z_score")
        unusual_features = {}
        for name in list(unusual.index)[:3]:
            unusual_features[name] = float(z[name])

        return {
            "anomaly_score": round(score, 4),
            "threshold": round(self.threshold, 4),
            "is_anomaly": bool(by_forest or by_z),
            "detected_by": " + ".join(detected_by),
            "unusual_features": unusual_features,
        }

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @staticmethod
    def load(path):
        if Path(path).exists():
            return joblib.load(path)
        return None


# ---- data drift -----------------------------------------------------------------------

def psi(reference, current, bins=10):
    """Population Stability Index. Numbers: 10 quantile bins of the reference. Text: categories."""
    reference = reference.dropna()
    current = current.dropna()
    if reference.empty or current.empty:
        return 0.0
    if pd.api.types.is_numeric_dtype(reference):
        edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
        edges[0] = -np.inf
        edges[-1] = np.inf
        ref = pd.cut(reference, edges).value_counts(normalize=True, sort=False)
        cur = pd.cut(current, edges).value_counts(normalize=True, sort=False)
    else:
        categories = sorted(set(reference) | set(current))
        ref = reference.value_counts(normalize=True).reindex(categories, fill_value=0)
        cur = current.value_counts(normalize=True).reindex(categories, fill_value=0)
    ref = ref.clip(lower=1e-4)
    cur = cur.clip(lower=1e-4)
    return float(((cur - ref) * np.log(cur / ref)).sum())


def drift_checks(reference, current, psi_threshold, ks_pvalue):
    """reference/current: columns unit_price_usd, quantity, country, payment_method, status."""
    results = []
    for col in ["unit_price_usd", "quantity", "country", "payment_method", "status"]:
        if col not in reference or col not in current or reference[col].dropna().empty:
            continue
        ref = reference[col]
        cur = current[col]
        value = psi(ref, cur)
        row = {"column": col, "psi": round(value, 4), "ks_statistic": None, "ks_pvalue": None}
        drifted = value > psi_threshold
        if pd.api.types.is_numeric_dtype(ref):
            ks = stats.ks_2samp(ref.dropna(), cur.dropna())
            row["ks_statistic"] = round(float(ks.statistic), 4)
            row["ks_pvalue"] = float(ks.pvalue)
            if ks.pvalue < ks_pvalue and ks.statistic > 0.1:
                drifted = True
        row["drifted"] = bool(drifted)
        results.append(row)
    return results
