"""Metadata store: the pipeline's "black box recorder".

Every run records its status, per-task timings and row counts, a schema
snapshot of each source and a statistical profile of every column. Phase 3
(anomaly detection) learns its baselines from these tables.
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


def schema_of(df: pd.DataFrame) -> list[list[str]]:
    return [[col, str(dtype)] for col, dtype in df.dtypes.items()]


def schema_hash(schema: list[list[str]]) -> str:
    return hashlib.sha256(json.dumps(schema).encode()).hexdigest()[:16]


def profile_dataframe(df: pd.DataFrame) -> list[dict]:
    rows = len(df)
    profile = []
    for col in df.columns:
        s = df[col]
        nulls = int(s.isna().sum())
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        non_null = s.dropna()
        profile.append({
            "column_name": col,
            "dtype": str(s.dtype),
            "row_count": rows,
            "null_count": nulls,
            "null_rate": nulls / rows if rows else 0.0,
            "distinct_count": int(s.nunique(dropna=True)),
            "mean": float(s.mean()) if numeric and len(non_null) else None,
            "std": float(s.std()) if numeric and len(non_null) > 1 else None,
            "min": str(non_null.min()) if len(non_null) else None,
            "max": str(non_null.max()) if len(non_null) else None,
        })
    return profile


class MetadataStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def _connect(self):
        return connect(self.db_path)

    def start_run(self, run_id, pipeline_name, batch_date, started_at):
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO pipeline_runs (run_id, pipeline_name, batch_date, status, started_at) VALUES (?,?,?,?,?)",
                (run_id, pipeline_name, batch_date, "running", started_at))

    def finish_run(self, run_id, status, finished_at, duration_s, error):
        with self._connect() as conn:
            conn.execute(
                "UPDATE pipeline_runs SET status=?, finished_at=?, duration_s=?, error=? WHERE run_id=?",
                (status, finished_at, duration_s, error, run_id))

    def log_task(self, run_id, task_name, status, attempt, started_at, finished_at, duration_s, stats, error):
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO task_runs (run_id, task_name, status, attempt, started_at, finished_at,
                   duration_s, rows_in, rows_out, stats_json, error) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, task_name, status, attempt, started_at, finished_at, duration_s,
                 stats.get("rows_in"), stats.get("rows_out"), json.dumps(stats, default=str), error))

    def save_snapshot(self, run_id, batch_date, source, df: pd.DataFrame) -> str:
        """Store schema + column profile of a dataset; returns the schema hash."""
        schema = schema_of(df)
        digest = schema_hash(schema)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO schema_snapshots (run_id, batch_date, source, schema_hash, schema_json) VALUES (?,?,?,?,?)",
                (run_id, batch_date, source, digest, json.dumps(schema)))
            conn.executemany(
                """INSERT INTO data_profiles (run_id, batch_date, source, column_name, dtype, row_count,
                   null_count, null_rate, distinct_count, mean, std, min, max)
                   VALUES (:run_id, :batch_date, :source, :column_name, :dtype, :row_count, :null_count,
                   :null_rate, :distinct_count, :mean, :std, :min, :max)""",
                [{"run_id": run_id, "batch_date": batch_date, "source": source, **p} for p in profile_dataframe(df)])
        return digest

    def query(self, sql: str, params=()) -> pd.DataFrame:
        with self._connect() as conn:
            return pd.read_sql_query(sql, conn, params=params)
