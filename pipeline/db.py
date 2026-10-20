"""SQLite connection helper shared by ingestion and loading."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def connect(db_path: Path):
    """Commit on success, roll back on error, and always close (avoids file locks on Windows)."""
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()
