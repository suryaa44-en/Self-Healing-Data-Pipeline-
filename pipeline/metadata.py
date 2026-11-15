"""Metadata store: the pipeline's "black box recorder".

Every run records its status, how long each task took, row counts, the columns
of each source (schema snapshot) and simple statistics for every column.
"""
import hashlib
import json
from pathlib import Path

import pandas as pd

from pipeline.db import connect

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id TEXT PRIMARY KEY,
    pipeline_name TEXT,
    batch_date TEXT,
    status TEXT,
    started_at TEXT,
    finished_at TEXT,
    duration_s REAL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS task_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    task_name TEXT,
    status TEXT,
    attempt INTEGER,
    started_at TEXT,
    finished_at TEXT,
    duration_s REAL,
    rows_in INTEGER,
    rows_out INTEGER,
    stats_json TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS schema_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    batch_date TEXT,
    source TEXT,
    schema_hash TEXT,
    schema_json TEXT
);
CREATE TABLE IF NOT EXISTS data_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    batch_date TEXT,
    source TEXT,
    column_name TEXT,
    dtype TEXT,
    row_count INTEGER,
    null_count INTEGER,
    null_rate REAL,
    distinct_count INTEGER,
    mean REAL,
    std REAL,
    min TEXT,
    max TEXT
);
"""

PROFILE_SQL = """
INSERT INTO data_profiles (run_id, batch_date, source, column_name, dtype, row_count, null_count,
    null_rate, distinct_count, mean, std, min, max)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def schema_of(df):
    """List of [column name, data type]."""
    schema = []
    for col in df.columns:
        schema.append([col, str(df[col].dtype)])
    return schema


def schema_hash(schema):
    """A short fingerprint: it changes when any column name or type changes."""
    return hashlib.sha256(json.dumps(schema).encode()).hexdigest()[:16]


def profile_dataframe(df):
    """Simple statistics for every column: empty cells, different values, mean, min, max."""
    rows = len(df)
    profile = []
    for col in df.columns:
        s = df[col]
        nulls = int(s.isna().sum())
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        non_null = s.dropna()
        p = {"column_name": col, "dtype": str(s.dtype), "row_count": rows, "null_count": nulls,
             "null_rate": 0.0, "distinct_count": int(s.nunique(dropna=True)),
             "mean": None, "std": None, "min": None, "max": None}
        if rows:
            p["null_rate"] = nulls / rows
        if numeric and len(non_null) > 0:
            p["mean"] = float(s.mean())
        if numeric and len(non_null) > 1:
            p["std"] = float(s.std())
        if len(non_null) > 0:
            p["min"] = str(non_null.min())
            p["max"] = str(non_null.max())
        profile.append(p)
    return profile


class MetadataStore:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect(self.db_path) as conn:
            conn.executescript(SCHEMA_SQL)

    def start_run(self, run_id, pipeline_name, batch_date, started_at):
        with connect(self.db_path) as conn:
            conn.execute("INSERT INTO pipeline_runs (run_id, pipeline_name, batch_date, status, started_at) "
                         "VALUES (?, ?, ?, ?, ?)", (run_id, pipeline_name, batch_date, "running", started_at))

    def finish_run(self, run_id, status, finished_at, duration_s, error):
        with connect(self.db_path) as conn:
            conn.execute("UPDATE pipeline_runs SET status = ?, finished_at = ?, duration_s = ?, error = ? "
                         "WHERE run_id = ?", (status, finished_at, duration_s, error, run_id))

    def log_task(self, run_id, task_name, status, attempt, started_at, finished_at, duration_s, stats, error):
        with connect(self.db_path) as conn:
            conn.execute("INSERT INTO task_runs (run_id, task_name, status, attempt, started_at, finished_at, "
                         "duration_s, rows_in, rows_out, stats_json, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (run_id, task_name, status, attempt, started_at, finished_at, duration_s,
                          stats.get("rows_in"), stats.get("rows_out"), json.dumps(stats, default=str), error))

    def save_snapshot(self, run_id, batch_date, source, df):
        """Save the columns and column statistics of a table. Returns the schema fingerprint."""
        schema = schema_of(df)
        digest = schema_hash(schema)
        rows = []
        for p in profile_dataframe(df):
            rows.append((run_id, batch_date, source, p["column_name"], p["dtype"], p["row_count"],
                         p["null_count"], p["null_rate"], p["distinct_count"], p["mean"], p["std"],
                         p["min"], p["max"]))
        with connect(self.db_path) as conn:
            conn.execute("INSERT INTO schema_snapshots (run_id, batch_date, source, schema_hash, schema_json) "
                         "VALUES (?, ?, ?, ?, ?)", (run_id, batch_date, source, digest, json.dumps(schema)))
            conn.executemany(PROFILE_SQL, rows)
        return digest

    def query(self, sql, params=()):
        with connect(self.db_path) as conn:
            return pd.read_sql_query(sql, conn, params=params)
