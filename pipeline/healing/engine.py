"""AutoHeal engine: detect -> diagnose -> repair -> verify, for one batch of orders.

Rules:
  * A repair is applied automatically only if its confidence >= auto_apply_confidence.
  * Otherwise the row is held back and the repair waits in the review queue. The
    reviewer's approve/reject is applied the next time the batch runs.
  * Rows that cannot be repaired safely are quarantined, never guessed.
  * After repairing, every check runs again. Rows that still fail are put back to
    their original values and quarantined ("rolled back").
"""
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.datagen import COUNTRY_CURRENCY
from pipeline.db import connect
from pipeline.exceptions import NeedsReviewError, SchemaValidationError
from pipeline.healing import diagnosis
from pipeline.healing.detection import BatchAnomalyModel, drift_checks, find_near_duplicates
from pipeline.healing.features import batch_features
from pipeline.healing.imputation import impute
from pipeline.healing.recovery import fix_value, match_schema
from pipeline.healing.store import SCHEMA_DRIFT
from pipeline.quality import (is_missing, find_outliers, price_in_usd, quantity_limit, is_valid_format,
                              detect_issues, quality_score)
from pipeline.transformation import ORDER_COLUMNS

MISSING = "Missing Value"
DUPLICATE = "Duplicate Record"
NEAR_DUP = "Near Duplicate"
INVALID = "Invalid Format"
OUTLIER = "Outlier"
MISMATCH = "Country Mismatch"
ANOMALY = "Batch Anomaly"
DRIFT = "Data Drift"

UNREPAIRABLE = ["order_id", "product_id"]                                # cannot be guessed
SENTINELS = {"customer_id": "CUST-00000", "payment_method": "unknown"}  # "we don't know" markers
APPLIED = ["auto_applied", "approved"]
TIMESTAMP_GAP_LIMIT = 600   # seconds between neighbouring orders for a confident time estimate


class HealResult:
    """Everything the engine produces for one batch."""

    def __init__(self, orders, quarantined, repairs, incidents, features, anomaly, drift, summary):
        self.orders = orders            # healed rows (DataFrame)
        self.quarantined = quarantined  # quarantined + held-for-review rows (DataFrame)
        self.repairs = repairs          # list of dicts, one per repair
        self.incidents = incidents      # list of dicts, one per issue type + column
        self.features = features        # batch features (dict)
        self.anomaly = anomaly          # anomaly result (dict) or None
        self.drift = drift              # list of drift check dicts
        self.summary = summary          # quality before/after and row counts (dict)


def load_reference(warehouse_db, batch_date, days):
    """Recent clean orders from the warehouse (for schema matching and drift checks)."""
    if not Path(warehouse_db).exists():
        return pd.DataFrame()
    sql = ("SELECT quantity, unit_price, unit_price_usd, currency, country, payment_method, status "
           "FROM fact_orders WHERE batch_date < ? AND batch_date >= date(?, ?)")
    try:
        with connect(warehouse_db) as conn:
            return pd.read_sql_query(sql, conn, params=(batch_date, batch_date, "-" + str(days) + " day"))
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame()


def to_text(value):
    if value is None or pd.isna(value):
        return None
    return str(value)


class AutoHealEngine:
    def __init__(self, config, store, list_prices, model=None):
        self.config = config
        self.cfg = config["healing"]
        self.threshold = self.cfg["auto_apply_confidence"]
        self.store = store
        self.list_prices = list_prices
        if model is None:
            model = BatchAnomalyModel.load(config["paths"]["anomaly_model"])
        self.model = model
        if self.model is not None:
            self.model.calendar = config.get("calendar") or {}   # always the newest calendar

    def heal(self, raw, batch_date, rates, run_id="adhoc"):
        reference = load_reference(self.config["paths"]["warehouse_db"], batch_date, self.cfg["reference_days"])
        run = HealRun(self, raw, batch_date, rates, reference)
        return run.execute()


class HealRun:
    """Heals one batch. Keeps the working data and everything decided so far."""

    def __init__(self, engine, raw, batch_date, rates, reference):
        self.engine = engine
        self.threshold = engine.threshold
        self.list_prices = engine.list_prices
        self.batch_date = batch_date
        self.rates = rates
        self.reference = reference
        self.decisions = engine.store.decisions(batch_date)   # earlier human decisions
        self.df = raw.copy()
        self.df.columns = [str(c).strip() for c in self.df.columns]
        self.original = None
        self.repairs = []
        self.reviews = []
        self.extra_incidents = []
        self.held = {}         # row index -> reason (waiting for review)
        self.quarantine = {}   # row index -> reason

    # ---- small helpers ------------------------------------------------------------------

    def order_id(self, idx):
        # look it up in the original table: rows removed as duplicates are still there
        table = self.df
        if self.original is not None:
            table = self.original
        value = None
        if "order_id" in table and idx in table.index:
            value = table.at[idx, "order_id"]
        text = to_text(value)
        if text is None:
            return "row-" + str(idx + 1)
        return text

    def log(self, idx, col, issue, diag, action, old, new, conf, decision):
        if idx is None:
            row_no = None
            order_id = "*"
        else:
            row_no = int(idx) + 1
            order_id = self.order_id(idx)
        self.repairs.append({"row_no": row_no, "order_id": order_id, "column_name": col, "issue_type": issue,
                             "diagnosis": diag, "action": action, "old_value": to_text(old),
                             "new_value": to_text(new), "confidence": round(float(conf), 4),
                             "decision": decision})

    def decide(self, idx, col, issue, conf, proposed, original, diag):
        """Returns (decision, value to apply). A human decision always beats the rule."""
        key = (self.order_id(idx), col, issue)
        if key in self.decisions:
            status = self.decisions[key][0]
            approved_value = self.decisions[key][1]
            if approved_value is None:
                approved_value = proposed
            return status, approved_value
        if conf >= self.threshold:
            return "auto_applied", proposed
        self.reviews.append({"batch_date": self.batch_date, "order_id": key[0], "column_name": col,
                             "issue_type": issue, "original_value": to_text(original),
                             "proposed_value": to_text(proposed), "confidence": round(float(conf), 4),
                             "diagnosis": diag})
        if idx not in self.held:
            self.held[idx] = "pending review: " + issue + " in " + col
        return "pending_review", proposed

    def set_value(self, idx, col, issue, diag, action, new, conf):
        old = self.df.at[idx, col]
        decision, value = self.decide(idx, col, issue, conf, new, old, diag)
        if decision in APPLIED:
            self.df.at[idx, col] = value
        elif decision == "rejected":
            if idx not in self.quarantine:
                self.quarantine[idx] = "reviewer rejected repair: " + issue + " in " + col
        self.log(idx, col, issue, diag, action, old, value, conf, decision)

    def add_quarantine(self, idx, reason):
        if idx not in self.quarantine:
            self.quarantine[idx] = reason

    def live_rows(self):
        """Rows still in the batch and not quarantined."""
        return self.df.index.difference(list(self.quarantine.keys()))

    # ---- step 1: schema --------------------------------------------------------------------

    def fix_schema(self):
        proposals, ignored = match_schema(self.df, self.reference, self.engine.store.aliases())
        mapping = {}
        blocked = []
        for p in proposals:
            status = self.decisions.get(("*", p["target"], SCHEMA_DRIFT))
            approved = status is not None and status[0] == "approved" and status[1] == p["source"]
            diag = (f"Source column '{p['source']}' looks like '{p['target']}' "
                    f"(name similarity {p['name_similarity']:.2f}, value similarity {p['value_similarity']:.2f})")

            if p["learned"] or approved or p["confidence"] >= self.threshold:
                mapping[p["source"]] = p["target"]
                if p["learned"]:
                    action = "mapped using learned alias"
                elif approved:
                    action = "mapped (approved by reviewer)"
                else:
                    action = "adaptive schema mapping"
                if approved:
                    decision = "approved"
                else:
                    decision = "auto_applied"
                self.log(None, p["target"], SCHEMA_DRIFT, diag, action, p["source"], p["target"],
                         p["confidence"], decision)
            elif status is not None and status[0] == "rejected":
                raise SchemaValidationError(f"Reviewer rejected mapping '{p['source']}' -> '{p['target']}'",
                                            [p["target"]], [p["source"]])
            else:
                blocked.append({"batch_date": self.batch_date, "order_id": "*", "column_name": p["target"],
                                "issue_type": SCHEMA_DRIFT, "original_value": None, "proposed_value": p["source"],
                                "confidence": p["confidence"], "diagnosis": diag})
                self.log(None, p["target"], SCHEMA_DRIFT, diag, "mapping proposed", p["source"], p["target"],
                         p["confidence"], "pending_review")

        blocked_targets = []
        for b in blocked:
            blocked_targets.append(b["column_name"])
        still_missing = []
        for c in ORDER_COLUMNS:
            if c not in self.df.columns and c not in mapping.values() and c not in blocked_targets:
                still_missing.append(c)
        if still_missing:
            raise SchemaValidationError(f"Columns {still_missing} are missing and no source column matches them",
                                        still_missing, ignored)

        if blocked:
            self.engine.store.add_reviews(blocked)
            names = []
            for b in blocked:
                names.append(f"{b['proposed_value']}->{b['column_name']} ({b['confidence']:.2f})")
            raise NeedsReviewError("schema mapping needs approval: " + ", ".join(names))

        for col in ignored:
            self.extra_incidents.append({"issue_type": SCHEMA_DRIFT, "column_name": col, "affected": 0,
                                         "auto_applied": 0, "pending_review": 0, "quarantined": 0,
                                         "diagnosis": f"New column '{col}' is not in the expected schema; ignored"})
        self.df = self.df.rename(columns=mapping)[ORDER_COLUMNS].reset_index(drop=True)
        self.original = self.df.copy()
        # the "too many items" limit, worked out once from the incoming batch and used by every check
        valid_qty = self.original["quantity"].where(is_valid_format(self.original["quantity"], "quantity"))
        self.qty_limit = quantity_limit(pd.to_numeric(valid_qty, errors="coerce").dropna())

    # ---- step 2: exact duplicates ------------------------------------------------------------

    def remove_duplicates(self):
        is_dup = self.df.duplicated(keep="first")
        for idx in self.df.index[is_dup]:
            self.log(idx, "(entire row)", DUPLICATE, "Exact copy of an earlier row (record delivered twice)",
                     "removed duplicate", None, None, 1.0, "auto_applied")
        self.df = self.df[~is_dup]

    # ---- step 3: formats ----------------------------------------------------------------------

    def fix_formats(self):
        for col in ORDER_COLUMNS:
            frame = self.df.loc[self.live_rows()]
            bad = ~is_missing(frame[col]) & ~is_valid_format(frame[col], col)
            for idx in frame.index[bad]:
                new, conf, how = fix_value(col, self.df.at[idx, col], self.batch_date)
                diag = diagnosis.format_cause(col)
                if new is None:
                    # cannot fix: blank it, the missing-value step will deal with it
                    self.log(idx, col, INVALID, diag, "blanked unfixable value for imputation",
                             self.df.at[idx, col], None, 1.0, "auto_applied")
                    self.df.at[idx, col] = np.nan
                else:
                    self.set_value(idx, col, INVALID, diag, how, new, conf)

    # ---- step 4: near-duplicates (after formats, so differently written copies match) -------

    def remove_near_duplicates(self):
        window = self.engine.cfg["near_duplicate_seconds"]
        near = find_near_duplicates(self.df, window)
        for i in range(len(near)):
            dup_idx = near["dup_index"].iloc[i]
            original_idx = near["original_index"].iloc[i]
            gap = near["gap_seconds"].iloc[i]
            conf = round(max(0.0, 1 - gap / (2 * window)), 4)
            diag = diagnosis.near_duplicate_cause(gap)
            decision, _ = self.decide(dup_idx, "(entire row)", NEAR_DUP, conf, "remove",
                                      self.order_id(original_idx), diag)
            self.log(dup_idx, "(entire row)", NEAR_DUP, diag, "remove (repeats " + self.order_id(original_idx) + ")",
                     None, None, conf, decision)
            if decision in APPLIED:
                self.df = self.df.drop(index=dup_idx)

    # ---- step 5: outliers ---------------------------------------------------------------------

    def fix_outliers(self):
        frame = self.df.loc[self.live_rows()]
        qty_out, price_out = find_outliers(frame, self.list_prices, self.rates, self.qty_limit)
        ratio = price_in_usd(frame, self.rates) / frame["product_id"].map(self.list_prices)

        for idx in frame.index[price_out]:
            factor, diag = diagnosis.price_outlier_cause(ratio[idx])
            if factor is None:
                self.add_quarantine(idx, "outlier price with no known cause")
                self.log(idx, "unit_price", OUTLIER, diag, "quarantined", frame.at[idx, "unit_price"], None, 0.0,
                         "quarantined")
                continue
            new = f"{float(frame.at[idx, 'unit_price']) / factor:.2f}"
            if 0.85 <= ratio[idx] / factor <= 1.10:
                conf = 0.95
            else:
                conf = 0.6
            self.set_value(idx, "unit_price", OUTLIER, diag, f"decimal shift corrected (/{factor:g})", new, conf)

        if not qty_out.any():
            return
        valid_qty = frame["quantity"].where(is_valid_format(frame["quantity"], "quantity"))
        qty = pd.to_numeric(valid_qty, errors="coerce")
        fence = int(quantity_limit(qty[~qty_out].dropna()))
        # never cap above the limit the double-check uses, or the fix would fail its own check
        fence = min(fence, int(self.qty_limit))
        for idx in frame.index[qty_out]:
            diag = diagnosis.quantity_outlier_cause(qty[idx], fence)
            self.set_value(idx, "quantity", OUTLIER, diag, f"cap to {fence} (true value unknown)", str(fence), 0.3)

    # ---- step 6: country and currency must fit together ------------------------------------------

    def check_countries(self):
        """Example: country UK with currency INR. One of the two is wrong and we cannot know which,
        so a person decides. Switched off for shops that charge every country in one currency."""
        if not self.engine.cfg.get("check_country_currency", False):
            return
        frame = self.df.loc[self.live_rows()]
        expected = frame["country"].map(COUNTRY_CURRENCY)       # UK -> GBP
        mismatch = expected.notna() & frame["currency"].notna() & (expected != frame["currency"])
        for idx in frame.index[mismatch]:
            country = frame.at[idx, "country"]
            currency = frame.at[idx, "currency"]
            fits = [c for c in COUNTRY_CURRENCY if COUNTRY_CURRENCY[c] == currency]
            if len(fits) == 0:      # not a known currency: the format check already deals with it
                continue
            diag = f"Country '{country}' does not use {currency} (used by: {', '.join(fits)})"
            self.set_value(idx, "country", MISMATCH, diag, "suggest a country that fits the currency", fits[0], 0.5)

    # ---- step 7: missing values ---------------------------------------------------------------

    def fill_missing(self):
        for col in ORDER_COLUMNS:
            frame = self.df.loc[self.live_rows()]
            miss = is_missing(frame[col])
            if not miss.any():
                continue
            rows = frame.index[miss]
            diag = diagnosis.missing_pattern(frame, col, miss)

            if col in UNREPAIRABLE:
                for idx in rows:
                    self.add_quarantine(idx, "missing " + col + " (cannot be inferred)")
                    self.log(idx, col, MISSING, diag, "quarantined (identifier cannot be inferred)", None, None,
                             0.0, "quarantined")
            elif col == "customer_id":
                for idx in rows:
                    self.df.at[idx, col] = SENTINELS[col]
                    self.log(idx, col, MISSING, diag, "marked as unknown customer", None, SENTINELS[col], 1.0,
                             "auto_applied")
            elif col == "order_timestamp":
                self.fill_timestamps(rows, diag)
            else:
                result = impute(frame, col, rows, self.list_prices, self.rates)
                for idx in rows:
                    conf = float(result.confidence[idx])
                    new = result.values[idx]
                    if col in SENTINELS and conf < self.threshold:
                        # not worth guessing: say "unknown" instead
                        self.df.at[idx, col] = SENTINELS[col]
                        action = (f"marked as unknown (best imputer '{result.method}' is "
                                  f"only {conf:.0%} accurate)")
                        self.log(idx, col, MISSING, diag, action, None, SENTINELS[col], 1.0, "auto_applied")
                    else:
                        self.set_value(idx, col, MISSING, diag, f"ML imputation ({result.method})", new, conf)

    def fill_timestamps(self, rows, diag):
        """The file is in time order, so a missing time lies between its neighbours."""
        col = "order_timestamp"
        valid = self.df[col].where(is_valid_format(self.df[col], col))
        ts = pd.to_datetime(valid, errors="coerce")
        for idx in rows:
            before = ts.loc[:idx].dropna()
            after = ts.loc[idx:].dropna()
            if before.empty and after.empty:
                self.set_value(idx, col, MISSING, diag, "no neighbouring timestamps", None, 0.0)
                continue
            if before.empty:
                value = after.iloc[0]
                conf = 0.5
            elif after.empty:
                value = before.iloc[-1]
                conf = 0.5
            else:
                gap = (after.iloc[0] - before.iloc[-1]).total_seconds()
                value = before.iloc[-1] + (after.iloc[0] - before.iloc[-1]) / 2
                if gap <= TIMESTAMP_GAP_LIMIT:
                    conf = 0.85
                else:
                    conf = 0.5
            self.set_value(idx, col, MISSING, diag, "midpoint of neighbouring orders (file is time-ordered)",
                           value.floor("s").isoformat(), conf)

    # ---- step 8: verify ----------------------------------------------------------------------

    def verify(self):
        failed = {}   # row index -> reason; all are rolled back together at the end

        # a) imputed numbers must look like real numbers
        for col in ["unit_price", "quantity"]:
            imputed = []
            for r in self.repairs:
                if r["column_name"] == col and r["issue_type"] == MISSING and r["decision"] in APPLIED:
                    imputed.append(r)
            if len(imputed) < 5:
                continue
            valid = self.original[col].where(is_valid_format(self.original[col], col))
            known = pd.to_numeric(valid, errors="coerce")
            new_values = []
            for r in imputed:
                new_values.append(r["new_value"])
            values = pd.to_numeric(pd.Series(new_values), errors="coerce")
            if abs(values.mean() - known.mean()) > 3 * known.std():
                for r in imputed:
                    if r["row_no"] - 1 not in failed:
                        failed[r["row_no"] - 1] = "rolled back: implausible imputed " + col

        # b) run every check again on what is left.
        #    A value a person approved is kept: their decision beats the automatic check.
        human_ok = set()
        for r in self.repairs:
            if r["decision"] == "approved" and r["row_no"] is not None:   # column renames have no row
                human_ok.add((r["row_no"] - 1, r["column_name"]))
        excluded = list(self.quarantine.keys()) + list(self.held.keys())
        active = self.df.loc[self.df.index.difference(excluded)]
        issues = detect_issues(active, self.list_prices, self.rates, self.qty_limit)
        for i in range(len(issues)):
            idx = issues["row"].iloc[i] - 1
            if (idx, issues["column"].iloc[i]) in human_ok:
                continue
            if idx not in failed:
                failed[idx] = "failed verification: " + issues["issue_type"].iloc[i] + " in " + issues["column"].iloc[i]

        self.rollback(failed)

    def rollback(self, failed):
        """failed: {row index: reason}. Put those rows back to their original values and quarantine them."""
        rows = []
        for idx in failed:
            if idx in self.df.index:
                rows.append(idx)
        if len(rows) == 0:
            return
        self.df.loc[rows] = self.original.loc[rows]      # all rows in one step
        for idx in rows:
            self.add_quarantine(idx, failed[idx])
        row_numbers = set()
        for idx in rows:
            row_numbers.add(idx + 1)
        for r in self.repairs:
            if r["row_no"] in row_numbers and r["decision"] in APPLIED:
                r["decision"] = "rolled_back"

    # ---- run all steps ----------------------------------------------------------------------

    def execute(self):
        self.fix_schema()
        features = batch_features(self.original, self.rates)
        issues_before = detect_issues(self.original, self.list_prices, self.rates, self.qty_limit)
        score_before = quality_score(self.original, issues_before)

        self.remove_duplicates()
        self.fix_formats()
        self.remove_near_duplicates()
        self.fix_outliers()
        self.check_countries()
        self.fill_missing()
        self.verify()
        if self.reviews:
            self.engine.store.add_reviews(self.reviews)

        excluded = list(self.quarantine.keys()) + list(self.held.keys())
        healed = self.df.loc[self.df.index.difference(excluded)]
        score_after = quality_score(healed, detect_issues(healed, self.list_prices, self.rates, self.qty_limit))

        anomaly = None
        if self.engine.model is not None:
            anomaly = self.engine.model.score(features, self.batch_date)
        drift = self.check_drift(healed)

        auto_repairs = 0
        pending_repairs = 0
        for r in self.repairs:
            if r["decision"] in APPLIED:
                auto_repairs += 1
            if r["decision"] == "pending_review":
                pending_repairs += 1
        rows_pending = 0
        for idx in self.held:
            if idx not in self.quarantine:
                rows_pending += 1

        summary = {"score_before": round(score_before, 2), "score_after": round(score_after, 2),
                   "rows_in": len(self.original), "rows_out": len(healed),
                   "rows_quarantined": len(self.quarantine), "rows_pending": rows_pending,
                   "auto_repairs": auto_repairs, "pending_repairs": pending_repairs}
        return HealResult(healed.reset_index(drop=True), self.quarantine_table(), self.repairs,
                          self.make_incidents(anomaly, drift), features, anomaly, drift, summary)

    def check_drift(self, healed):
        if self.reference.empty or healed.empty:
            return []
        price = price_in_usd(healed, self.rates)
        if self.engine.model is not None:     # on a sale day, lower prices are normal
            price = price / self.engine.model.usual_ratio("mean_price_usd", self.batch_date)
        current = pd.DataFrame({"unit_price_usd": price,
                                "quantity": pd.to_numeric(healed["quantity"], errors="coerce"),
                                "country": healed["country"], "payment_method": healed["payment_method"],
                                "status": healed["status"]})
        return drift_checks(self.reference, current, self.engine.cfg["drift_psi_threshold"],
                            self.engine.cfg["drift_ks_pvalue"])

    def make_incidents(self, anomaly, drift):
        """One incident per (issue type, column), plus anomaly and drift alerts."""
        groups = {}
        order = []
        for r in self.repairs:
            key = (r["issue_type"], r["column_name"])
            if key not in groups:
                groups[key] = {"affected": 0, "decisions": {}, "diagnoses": {}}
                order.append(key)
            g = groups[key]
            g["affected"] += 1
            g["decisions"][r["decision"]] = g["decisions"].get(r["decision"], 0) + 1
            g["diagnoses"][r["diagnosis"]] = g["diagnoses"].get(r["diagnosis"], 0) + 1

        incidents = []
        for key in order:
            g = groups[key]
            d = g["decisions"]
            # pick the diagnosis seen most often for this issue
            top_diagnosis = None
            top_count = 0
            for text in g["diagnoses"]:
                if g["diagnoses"][text] > top_count:
                    top_diagnosis = text
                    top_count = g["diagnoses"][text]
            incidents.append({
                "issue_type": key[0], "column_name": key[1], "affected": g["affected"],
                "auto_applied": d.get("auto_applied", 0) + d.get("approved", 0),
                "pending_review": d.get("pending_review", 0),
                "quarantined": d.get("quarantined", 0) + d.get("rolled_back", 0) + d.get("rejected", 0),
                "diagnosis": top_diagnosis,
            })

        incidents = incidents + self.extra_incidents
        if anomaly is not None and anomaly["is_anomaly"]:
            incidents.append({"issue_type": ANOMALY, "column_name": "(batch)", "affected": len(self.original),
                              "auto_applied": 0, "pending_review": 0, "quarantined": 0,
                              "diagnosis": diagnosis.anomaly_cause(anomaly["unusual_features"])})
        for d in drift:
            if d["drifted"]:
                incidents.append({"issue_type": DRIFT, "column_name": d["column"], "affected": 0,
                                  "auto_applied": 0, "pending_review": 0, "quarantined": 0,
                                  "diagnosis": diagnosis.drift_cause(d) + "; flagged, data kept as received"})
        return incidents

    def quarantine_table(self):
        """Quarantined rows (original values) and held rows (current values), with reasons."""
        quarantined_rows = []
        for idx in self.quarantine:
            if idx in self.original.index:
                quarantined_rows.append(idx)
        held_rows = []
        for idx in self.held:
            if idx not in self.quarantine and idx in self.df.index:
                held_rows.append(idx)

        # take all rows at once (much faster than one row at a time)
        part1 = self.original.loc[quarantined_rows].copy()
        part1["reject_reason"] = [self.quarantine[i] for i in quarantined_rows]
        part1["rejected_stage"] = "heal"
        part2 = self.df.loc[held_rows].copy()
        part2["reject_reason"] = [self.held[i] for i in held_rows]
        part2["rejected_stage"] = "pending_review"
        if len(part1) == 0 and len(part2) == 0:
            return pd.DataFrame(columns=ORDER_COLUMNS + ["reject_reason", "rejected_stage"])
        return pd.concat([part1, part2]).sort_index().reset_index(drop=True)
