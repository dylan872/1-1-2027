"""The local database (data/aret.db): settings, saved results and read notifications.

Only flagged messages that passed the privacy layer are saved, for 30 days.
"""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "aret.db"
KEEP_FOR = timedelta(days=30)

DEFAULT_SETTINGS = {"paused": False, "demo": False, "notifications": True}

TABLES = """
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS results (
    key TEXT PRIMARY KEY,    -- fingerprint of the input and the rules
    source TEXT NOT NULL,    -- such as "chat:Mum" or "demo:email"
    rules TEXT NOT NULL,     -- fingerprint of the rules used
    saved TEXT NOT NULL,
    viewed TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY, at TEXT NOT NULL);
"""


def _open() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.execute("PRAGMA secure_delete = ON")  # overwrite deleted text, not just hide it
    db.executescript(TABLES)
    return db


def _now() -> str:
    return datetime.now().isoformat()


def fingerprint(*parts) -> str:
    """The same input always gives the same short code; any change gives a new one."""
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


# ---------- settings ----------

def get_settings() -> dict:
    with closing(_open()) as db:
        saved = {name: json.loads(value) for name, value in db.execute("SELECT * FROM settings")}
    return DEFAULT_SETTINGS | saved


def save_settings(changes: dict) -> dict:
    with closing(_open()) as db, db:
        db.executemany("REPLACE INTO settings VALUES (?, ?)", [(k, json.dumps(v)) for k, v in changes.items()])
    return get_settings()


# ---------- saved results ----------

def load_result(key: str) -> dict | None:
    with closing(_open()) as db, db:
        _delete_old(db)
        db.execute("UPDATE results SET viewed = ? WHERE key = ?", (_now(), key))
        row = db.execute("SELECT data FROM results WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def save_result(key: str, source: str, rules: str, data: dict) -> None:
    with closing(_open()) as db, db:
        db.execute("REPLACE INTO results VALUES (?, ?, ?, ?, ?, ?)",
                   (key, source, rules, _now(), _now(), json.dumps(data)))


def latest_results(prefix: str, rules: str) -> list[dict]:
    """The last viewed result of each source. Results made with other rules are deleted."""
    with closing(_open()) as db, db:
        _delete_old(db)
        mine = "substr(source, 1, ?) = ?"
        db.execute(f"DELETE FROM results WHERE {mine} AND rules != ?", (len(prefix), prefix, rules))
        rows = db.execute(
            f"SELECT source, data FROM results WHERE {mine} ORDER BY viewed", (len(prefix), prefix)
        ).fetchall()
    return [json.loads(data) for data in dict(rows).values()]  # dict() keeps the newest


def clear_saved() -> None:
    with closing(_open()) as db, db:
        db.execute("DELETE FROM results")
        db.execute("DELETE FROM seen")


def _delete_old(db: sqlite3.Connection) -> None:
    oldest = (datetime.now() - KEEP_FOR).isoformat()
    db.execute("DELETE FROM results WHERE saved < ?", (oldest,))
    db.execute("DELETE FROM seen WHERE at < ?", (oldest,))


# ---------- read notifications ----------

def seen_ids() -> set[str]:
    with closing(_open()) as db:
        return {row[0] for row in db.execute("SELECT id FROM seen")}


def mark_seen(ids: list[str]) -> None:
    with closing(_open()) as db, db:
        db.executemany("REPLACE INTO seen VALUES (?, ?)", [(i, _now()) for i in ids])
