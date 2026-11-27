# SPDX-License-Identifier: Apache-2.0
"""Atomic local token reservations and append-only gateway events."""

import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from wardline.core.errors import StorageUnavailable


class SQLiteStore:
    def __init__(self, path: str) -> None:
        self._path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA busy_timeout=10000")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS reservations (
              request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, user_id TEXT NOT NULL,
              reserved INTEGER NOT NULL, actual INTEGER, day TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reservations_run ON reservations(run_id);
            CREATE INDEX IF NOT EXISTS reservations_user_day ON reservations(user_id, day);
            CREATE TABLE IF NOT EXISTS idempotency (
              key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL,
              response TEXT, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
              event_type TEXT NOT NULL, occurred_at TEXT NOT NULL, payload TEXT NOT NULL
            );
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path, timeout=10, isolation_level="IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def reserve(
        self,
        run_id: str,
        user_id: str,
        request_id: str,
        amount: int,
        request_limit: int,
        run_limit: int,
        day_limit: int,
    ) -> bool:
        today = date.today().isoformat()
        try:
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute(
                    "SELECT 1 FROM reservations WHERE request_id=?", (request_id,)
                ).fetchone()
                if existing:
                    return True
                run = db.execute(
                    "SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) n "
                    "FROM reservations WHERE run_id=?",
                    (run_id,),
                ).fetchone()["n"]
                day = db.execute(
                    "SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) n "
                    "FROM reservations WHERE user_id=? AND day=?",
                    (user_id, today),
                ).fetchone()["n"]
                if amount > request_limit or run + amount > run_limit or day + amount > day_limit:
                    return False
                db.execute(
                    "INSERT INTO reservations(request_id,run_id,user_id,reserved,day) "
                    "VALUES(?,?,?,?,?)",
                    (request_id, run_id, user_id, amount, today),
                )
                return True
        except sqlite3.Error as exc:
            raise StorageUnavailable("SQLite could not reserve token budget") from exc

    def settle(self, request_id: str, actual: int) -> None:
        try:
            with self._connect() as db:
                db.execute(
                    "UPDATE reservations SET actual=? WHERE request_id=?",
                    (max(0, actual), request_id),
                )
        except sqlite3.Error as exc:
            raise StorageUnavailable("SQLite could not settle token usage") from exc

    def append_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        try:
            with self._connect() as db:
                db.execute(
                    "INSERT INTO events(run_id,event_type,occurred_at,payload) VALUES(?,?,?,?)",
                    (
                        run_id,
                        event_type,
                        datetime.now(UTC).isoformat(),
                        json.dumps(payload, sort_keys=True),
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageUnavailable("SQLite could not append run event") from exc

    def events(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT event_type,occurred_at,payload FROM events WHERE run_id=? ORDER BY id",
                (run_id,),
            ).fetchall()
            return [
                {
                    "event_type": r["event_type"],
                    "occurred_at": r["occurred_at"],
                    **json.loads(r["payload"]),
                }
                for r in rows
            ]

    @property
    def path(self) -> str:
        return self._path

    def check_ready(self) -> bool:
        try:
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("SAVEPOINT readiness_check")
                db.execute(
                    "INSERT INTO events(run_id,event_type,occurred_at,payload) VALUES(?,?,?,?)",
                    ("__readiness__", "probe", datetime.now(UTC).isoformat(), "{}"),
                )
                db.execute("ROLLBACK TO readiness_check")
                db.execute("RELEASE readiness_check")
                result = db.execute("PRAGMA quick_check").fetchone()
                return bool(result is not None and result[0] == "ok")
        except sqlite3.Error:
            return False

    def claim_idempotency(self, key: str, fingerprint: str) -> tuple[str, dict[str, object] | None]:
        try:
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT fingerprint,state,response FROM idempotency WHERE key=?", (key,)
                ).fetchone()
                now_dt = datetime.now(UTC)
                stale_cutoff = (now_dt - timedelta(days=1)).isoformat()
                db.execute(
                    "DELETE FROM idempotency WHERE state!='processing' AND updated_at<?",
                    (stale_cutoff,),
                )
                now = now_dt.isoformat()
                if row is None:
                    db.execute(
                        "INSERT INTO idempotency(key,fingerprint,state,updated_at) "
                        "VALUES(?,?,'processing',?)",
                        (key, fingerprint, now),
                    )
                    return "new", None
                if row["fingerprint"] != fingerprint:
                    return "conflict", None
                if row["state"] == "completed" and row["response"]:
                    return "cached", json.loads(row["response"])
                stale = False
                if row["state"] == "processing":
                    updated = datetime.fromisoformat(row["updated_at"])
                    stale = (datetime.now(UTC) - updated).total_seconds() > 600
                if row["state"] == "failed" or stale:
                    db.execute(
                        "UPDATE idempotency SET state='processing',response=NULL,updated_at=? "
                        "WHERE key=?",
                        (now, key),
                    )
                    return "new", None
                return "processing", None
        except sqlite3.Error as exc:
            raise StorageUnavailable("SQLite could not claim idempotency key") from exc

    def complete_idempotency(self, key: str, response: dict[str, object]) -> None:
        try:
            with self._connect() as db:
                db.execute(
                    "UPDATE idempotency SET state='completed',response=?,updated_at=? WHERE key=?",
                    (json.dumps(response, sort_keys=True), datetime.now(UTC).isoformat(), key),
                )
        except sqlite3.Error as exc:
            raise StorageUnavailable("SQLite could not save idempotent response") from exc

    def fail_idempotency(self, key: str) -> None:
        try:
            with self._connect() as db:
                db.execute(
                    "UPDATE idempotency SET state='failed',updated_at=? WHERE key=?",
                    (datetime.now(UTC).isoformat(), key),
                )
        except sqlite3.Error as exc:
            raise StorageUnavailable("SQLite could not mark idempotent request failed") from exc
