"""SQLite persistence for probe runs."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .probe import Report

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    run_id TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    url TEXT NOT NULL,
    ok INTEGER NOT NULL,
    latency_ms REAL NOT NULL,
    block INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS samples_run ON samples (run_id, endpoint);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    return connection


def record(connection: sqlite3.Connection, run_id: str, report: Report) -> int:
    """Insert every sample of one report and return the row count."""
    rows = [
        (
            run_id,
            report.endpoint.name,
            report.endpoint.url,
            1 if sample.ok else 0,
            round(sample.latency_ms, 3),
            sample.block,
            sample.error,
        )
        for sample in report.samples
    ]
    connection.executemany(
        "INSERT INTO samples (run_id, endpoint, url, ok, latency_ms, block, error)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    connection.commit()
    return len(rows)


def freshness(connection: sqlite3.Connection, run_id: str) -> list[tuple[str, int | None]]:
    """Highest block seen per endpoint for a single run."""
    cursor = connection.execute(
        "SELECT endpoint, MAX(block) FROM samples WHERE run_id = ?"
        " GROUP BY endpoint ORDER BY endpoint",
        (run_id,),
    )
    return [(name, block) for name, block in cursor.fetchall()]
