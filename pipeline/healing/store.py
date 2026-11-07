"""Saves what the AutoHeal engine does, in the same SQLite file as the run metadata.

review_queue holds repairs waiting for a human. When a reviewer approves a column
mapping it is also saved in schema_aliases, so the same rename is handled
automatically next time (the system learns from the approval).
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from pipeline.db import connect

SCHEMA_DRIFT = "Schema Drift"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS batch_features (
    run_id TEXT, batch_date TEXT, source TEXT,
    row_count INTEGER, null_rate REAL, dup_rate REAL, invalid_rate REAL, mean_price_usd REAL,
    mean_quantity REAL, distinct_customer_ratio REAL, completed_rate REAL,
    anomaly_score REAL, threshold REAL, is_anomaly INTEGER, detected_by TEXT, unusual_features TEXT
);
CREATE TABLE IF NOT EXISTS incidents (
    run_id TEXT, batch_date TEXT, issue_type TEXT, column_name TEXT, affected INTEGER,
    auto_applied INTEGER, pending_review INTEGER, quarantined INTEGER, diagnosis TEXT
);
CREATE TABLE IF NOT EXISTS repair_log (
    run_id TEXT, batch_date TEXT, row_no INTEGER, order_id TEXT, column_name TEXT, issue_type TEXT,
    diagnosis TEXT, action TEXT, old_value TEXT, new_value TEXT, confidence REAL, decision TEXT
);
CREATE TABLE IF NOT EXISTS review_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_date TEXT, order_id TEXT, column_name TEXT, issue_type TEXT,
    original_value TEXT, proposed_value TEXT, confidence REAL, diagnosis TEXT,
    status TEXT DEFAULT 'pending', created_at TEXT, decided_at TEXT,
    UNIQUE (batch_date, order_id, column_name, issue_type)
);
CREATE TABLE IF NOT EXISTS schema_aliases (
    alias TEXT PRIMARY KEY, column_name TEXT, source TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS quality_scores (
    run_id TEXT, batch_date TEXT, score_before REAL, score_after REAL, rows_in INTEGER, rows_out INTEGER,
    rows_quarantined INTEGER, rows_pending INTEGER, auto_repairs INTEGER, pending_repairs INTEGER
);
CREATE TABLE IF NOT EXISTS drift_checks (
    run_id TEXT, batch_date TEXT, column_name TEXT, psi REAL, ks_statistic REAL, ks_pvalue REAL, drifted INTEGER
);
"""

# New items are added; items still pending get the latest proposal; decided items are left alone.
ADD_REVIEW_SQL = """
INSERT INTO review_queue (batch_date, order_id, column_name, issue_type, original_value,
    proposed_value, confidence, diagnosis, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (batch_date, order_id, column_name, issue_type) DO UPDATE SET
    proposed_value = excluded.proposed_value, confidence = excluded.confidence, diagnosis = excluded.diagnosis
WHERE review_queue.status = 'pending'
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HealingStore:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect(self.db_path) as conn:
            conn.executescript(SCHEMA_SQL)

    def query(self, sql, params=()):
        with connect(self.db_path) as conn:
            return pd.read_sql_query(sql, conn, params=params)

    # ---- review queue -----------------------------------------------------------------------

    def add_reviews(self, items):
        rows = []
        for i in items:
            rows.append((i["batch_date"], i["order_id"], i["column_name"], i["issue_type"], i["original_value"],
                         i["proposed_value"], i["confidence"], i["diagnosis"], now()))
        with connect(self.db_path) as conn:
            conn.executemany(ADD_REVIEW_SQL, rows)

    def decisions(self, batch_date):
        """{(order_id, column, issue_type): (status, proposed_value)} for items already decided."""
        table = self.query("SELECT order_id, column_name, issue_type, status, proposed_value FROM review_queue "
                           "WHERE batch_date = ? AND status != 'pending'", (batch_date,))
        result = {}
        for i in range(len(table)):
            key = (table["order_id"].iloc[i], table["column_name"].iloc[i], table["issue_type"].iloc[i])
            result[key] = (table["status"].iloc[i], table["proposed_value"].iloc[i])
        return result

    def pending(self, batch_date=None):
        if batch_date:
            return self.query("SELECT * FROM review_queue WHERE status = 'pending' AND batch_date = ? ORDER BY id",
                              (batch_date,))
        return self.query("SELECT * FROM review_queue WHERE status = 'pending' ORDER BY id")

    def decide(self, ids, status):
        """Approve or reject review items by id. Returns how many were changed."""
        if status not in ["approved", "rejected"]:
            raise ValueError("status must be 'approved' or 'rejected'")
        changed = 0
        with connect(self.db_path) as conn:
            for item_id in ids:
                row = conn.execute("SELECT issue_type, column_name, proposed_value FROM review_queue "
                                   "WHERE status = 'pending' AND id = ?", (int(item_id),)).fetchone()
                if row is None:
                    continue
                conn.execute("UPDATE review_queue SET status = ?, decided_at = ? WHERE id = ?",
                             (status, now(), int(item_id)))
                changed += 1
                # an approved column mapping is remembered for next time
                if status == "approved" and row[0] == SCHEMA_DRIFT:
                    conn.execute("INSERT OR REPLACE INTO schema_aliases (alias, column_name, source, created_at) "
                                 "VALUES (?, ?, ?, ?)", (row[2], row[1], "approved", now()))
        return changed

    def aliases(self):
        """{incoming column name: expected column name} learned from approvals."""
        table = self.query("SELECT alias, column_name FROM schema_aliases")
        result = {}
        for i in range(len(table)):
            result[table["alias"].iloc[i]] = table["column_name"].iloc[i]
        return result

    # ---- results ---------------------------------------------------------------------------

    def save_features(self, run_id, batch_date, source, features, anomaly):
        row = {"run_id": run_id, "batch_date": batch_date, "source": source}
        row.update(features)
        if anomaly:
            row["anomaly_score"] = anomaly.get("anomaly_score")
            row["threshold"] = anomaly.get("threshold")
            row["is_anomaly"] = int(bool(anomaly.get("is_anomaly")))
            row["detected_by"] = anomaly.get("detected_by")
            row["unusual_features"] = json.dumps(anomaly.get("unusual_features", {}))
        else:
            row["anomaly_score"] = None
            row["threshold"] = None
            row["is_anomaly"] = None
            row["detected_by"] = None
            row["unusual_features"] = json.dumps({})
        self.insert("batch_features", [row])

    def save_history_features(self, features):
        with connect(self.db_path) as conn:
            conn.execute("DELETE FROM batch_features WHERE source = 'history'")
        table = features.copy()
        table["run_id"] = None
        table["source"] = "history"
        self.insert("batch_features", table.to_dict("records"))

    def save_result(self, run_id, batch_date, result):
        repairs = []
        for r in result.repairs:
            row = {"run_id": run_id, "batch_date": batch_date}
            row.update(r)
            repairs.append(row)
        self.insert("repair_log", repairs)

        incidents = []
        for i in result.incidents:
            row = {"run_id": run_id, "batch_date": batch_date}
            row.update(i)
            incidents.append(row)
        self.insert("incidents", incidents)

        drift = []
        for d in result.drift:
            drift.append({"run_id": run_id, "batch_date": batch_date, "column_name": d["column"], "psi": d["psi"],
                          "ks_statistic": d["ks_statistic"], "ks_pvalue": d["ks_pvalue"],
                          "drifted": int(d["drifted"])})
        self.insert("drift_checks", drift)

        score = {"run_id": run_id, "batch_date": batch_date}
        score.update(result.summary)
        self.insert("quality_scores", [score])

        self.save_features(run_id, batch_date, "run", result.features, result.anomaly)

    def insert(self, table, rows):
        """Insert a list of dicts (all with the same keys) into a table."""
        if not rows:
            return
        columns = list(rows[0].keys())
        placeholders = ", ".join(["?"] * len(columns))
        sql = "INSERT INTO " + table + " (" + ", ".join(columns) + ") VALUES (" + placeholders + ")"
        values = []
        for r in rows:
            values.append([r.get(c) for c in columns])
        with connect(self.db_path) as conn:
            conn.executemany(sql, values)
