"""Repair proposals. Each one has a confidence from 0 to 1; the engine only applies
it automatically when the confidence is high enough."""
import re
from datetime import datetime
from difflib import SequenceMatcher

import pandas as pd
from scipy import stats

from pipeline.healing.detection import schema_differences
from pipeline.quality import fix_format, is_missing, is_valid_format

NAME_WEIGHT = 0.4
VALUE_WEIGHT = 0.6
NUMERIC_COLUMNS = ["quantity", "unit_price"]
ID_COLUMNS = ["order_id", "customer_id", "product_id"]
DATE_FORMATS = ["%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M", "%Y/%m/%d %H:%M:%S",
                "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M"]


# ---- adaptive schema mapping -----------------------------------------------------------

def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def value_similarity(values, target, reference):
    """How much the values look like the target column: format fit, then distribution
    (numbers, KS test) or category overlap with recent clean data."""
    present = values[~is_missing(values)]
    if present.empty:
        return 0.0
    fit = float(is_valid_format(present, target).mean())
    if reference.empty or target not in reference or target in ID_COLUMNS or target == "order_timestamp":
        return round(fit, 4)
    ref = reference[target].dropna()
    if target in NUMERIC_COLUMNS:
        cur = pd.to_numeric(present, errors="coerce").dropna()
        if cur.empty:
            return 0.0
        ks = stats.ks_2samp(pd.to_numeric(ref, errors="coerce").dropna(), cur).statistic
        return round(fit * (1 - float(ks)), 4)
    overlap = float(present.isin(set(ref.astype(str))).mean())
    return round(fit * overlap, 4)


def make_proposal(source, target, confidence, name_similarity, value_similarity, learned):
    return {"source": source, "target": target, "confidence": confidence,
            "name_similarity": name_similarity, "value_similarity": value_similarity, "learned": learned}


def get_confidence(proposal):
    return proposal["confidence"]


def match_schema(df, reference, aliases):
    """For each missing expected column, propose the incoming column that matches it best.
    Returns (proposals, unexpected columns left unmatched)."""
    missing, extra = schema_differences(df)

    # score every (incoming column, expected column) pair
    scored = []
    for target in missing:
        for source in extra:
            if aliases.get(source) == target:
                scored.append(make_proposal(source, target, 1.0, 1.0, 1.0, True))
                continue
            name = round(SequenceMatcher(None, clean_name(source), clean_name(target)).ratio(), 4)
            value = value_similarity(df[source], target, reference)
            confidence = round(NAME_WEIGHT * name + VALUE_WEIGHT * value, 4)
            scored.append(make_proposal(source, target, confidence, name, value, False))

    # take the best pairs first; each column can be used once
    scored = sorted(scored, key=get_confidence, reverse=True)
    proposals = []
    used_sources = []
    used_targets = []
    for p in scored:
        if p["source"] in used_sources or p["target"] in used_targets:
            continue
        best_rival = None
        for q in scored:
            if q["target"] == p["target"] and q["source"] != p["source"] and q["source"] not in used_sources:
                if best_rival is None or q["confidence"] > best_rival:
                    best_rival = q["confidence"]
        # two incoming columns fit equally well: ambiguous, so lower the confidence
        if best_rival is not None and best_rival >= p["confidence"] - 0.05 and not p["learned"]:
            p["confidence"] = min(p["confidence"], 0.6)
        proposals.append(p)
        used_sources.append(p["source"])
        used_targets.append(p["target"])

    unmatched = []
    for c in extra:
        if c not in used_sources:
            unmatched.append(c)
    return proposals, unmatched


# ---- format repair ------------------------------------------------------------------------

def fix_timestamp(value, batch_date):
    """Try every known date format. If two readings disagree (05/10 = 5 Oct or 10 May?),
    the one that falls on the batch date wins: the batch date is the evidence."""
    parsed = []
    for fmt in DATE_FORMATS:
        try:
            d = datetime.strptime(str(value).strip(), fmt)
        except ValueError:
            continue
        if d not in parsed:
            parsed.append(d)
    if len(parsed) == 0:
        return None, 0.0, "unparseable date"

    on_batch = []
    for d in parsed:
        if d.date().isoformat() == batch_date:
            on_batch.append(d)

    if len(parsed) == 1:
        if len(on_batch) > 0:
            return parsed[0].isoformat(), 0.95, "date reformatted"
        return parsed[0].isoformat(), 0.7, "date reformatted"
    if len(on_batch) == 1:
        return on_batch[0].isoformat(), 0.9, "ambiguous date resolved using the batch date"
    return min(parsed).isoformat(), 0.4, "ambiguous date (day/month order unclear)"


def fix_value(col, value, batch_date):
    """Returns (fixed value or None, confidence, what was done)."""
    if col == "order_timestamp":
        return fix_timestamp(value, batch_date)
    fixed = fix_format(col, value)
    if fixed is None:
        return None, 0.0, "unfixable format"
    return fixed, 0.95, "format corrected"
