"""SQLite storage for shooting sessions and individual shots.

A fresh connection is opened per call (with a short busy timeout) so the Flask
request threads and the background detector thread can write safely without
sharing a connection object.
"""

import os
import sqlite3
import threading
from datetime import datetime, timezone

_DB_PATH = "data/laser_target.db"
_INIT_LOCK = threading.Lock()


def configure(db_path):
    """Point the module at a database file and create the schema if needed."""
    global _DB_PATH
    _DB_PATH = db_path
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    init_db()


def _connect():
    conn = sqlite3.connect(_DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db():
    with _INIT_LOCK, _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL UNIQUE,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                started_at  TEXT NOT NULL,
                ended_at    TEXT,
                profile     TEXT,
                notes       TEXT,
                user_id     INTEGER REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS shots (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                ts          TEXT NOT NULL,
                x_px        REAL NOT NULL,
                y_px        REAL NOT NULL,
                x_norm      REAL NOT NULL,
                y_norm      REAL NOT NULL,
                dist_norm   REAL NOT NULL,
                ring        INTEGER NOT NULL,
                points      INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_shots_session ON shots(session_id);
            """
        )
        _migrate(conn)


def _migrate(conn):
    """Bring an existing database up to the current schema."""
    # Add sessions.user_id to databases created before multi-user support.
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(sessions)")]
    if "user_id" not in cols:
        conn.execute(
            "ALTER TABLE sessions ADD COLUMN user_id INTEGER REFERENCES users(id)"
        )

    # Index depends on user_id existing, so create it after the ALTER above.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)"
    )

    # Ensure at least one user exists and adopt any orphan sessions.
    row = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
    if row is None:
        cur = conn.execute(
            "INSERT INTO users (name, created_at) VALUES (?, ?)",
            ("Default", _now()),
        )
        default_id = cur.lastrowid
    else:
        default_id = row["id"]
    conn.execute(
        "UPDATE sessions SET user_id = ? WHERE user_id IS NULL", (default_id,)
    )


# --- Users ------------------------------------------------------------------

def list_users():
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT u.*, COUNT(s.id) AS session_count
            FROM users u
            LEFT JOIN sessions s ON s.user_id = u.id
            GROUP BY u.id
            ORDER BY u.name COLLATE NOCASE
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_user(user_id):
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None


def create_user(name):
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO users (name, created_at) VALUES (?, ?)",
            (name, _now()),
        )
        new_id = cur.lastrowid
    return get_user(new_id)


def rename_user(user_id, name):
    with _connect() as conn:
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (name, user_id))


def user_session_count(user_id):
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM sessions WHERE user_id = ?", (user_id,)
        ).fetchone()
        return row["c"]


def delete_user(user_id, cascade=False):
    """Delete a user. Sessions (and their shots) are removed when cascade=True."""
    with _connect() as conn:
        if cascade:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def default_user_id():
    with _connect() as conn:
        row = conn.execute(
            "SELECT id FROM users ORDER BY id LIMIT 1"
        ).fetchone()
        return row["id"] if row else None


# --- Sessions ---------------------------------------------------------------

def create_session(name, user_id=None, profile=None):
    """Start a new session. Any currently-open session is closed first."""
    if user_id is None:
        user_id = default_user_id()
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET ended_at = ? WHERE ended_at IS NULL",
            (_now(),),
        )
        cur = conn.execute(
            "INSERT INTO sessions (name, started_at, profile, user_id) "
            "VALUES (?, ?, ?, ?)",
            (name, _now(), profile, user_id),
        )
        new_id = cur.lastrowid
    # Connection has committed on exiting the block; now the row is visible.
    return get_session(new_id)


def end_session(session_id=None):
    """Close a specific session, or the active one when no id is given."""
    with _connect() as conn:
        if session_id is None:
            conn.execute(
                "UPDATE sessions SET ended_at = ? WHERE ended_at IS NULL",
                (_now(),),
            )
        else:
            conn.execute(
                "UPDATE sessions SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
                (_now(), session_id),
            )


def get_active_session():
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT s.*, u.name AS user_name
            FROM sessions s
            LEFT JOIN users u ON u.id = s.user_id
            WHERE s.ended_at IS NULL
            ORDER BY s.id DESC LIMIT 1
            """
        ).fetchone()
        return dict(row) if row else None


def get_session(session_id):
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT s.*, u.name AS user_name
            FROM sessions s
            LEFT JOIN users u ON u.id = s.user_id
            WHERE s.id = ?
            """,
            (session_id,),
        ).fetchone()
        return dict(row) if row else None


def list_sessions(user_id=None):
    """Return sessions (optionally filtered by user) with aggregate scores."""
    query = (
        """
        SELECT s.*, u.name AS user_name,
               COUNT(sh.id)                         AS shot_count,
               COALESCE(SUM(sh.points), 0)          AS total_points,
               COALESCE(ROUND(AVG(sh.points), 2), 0) AS avg_points
        FROM sessions s
        LEFT JOIN users u ON u.id = s.user_id
        LEFT JOIN shots sh ON sh.session_id = s.id
        """
    )
    params = ()
    if user_id is not None:
        query += " WHERE s.user_id = ?"
        params = (user_id,)
    query += " GROUP BY s.id ORDER BY s.id DESC"
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def delete_session(session_id):
    with _connect() as conn:
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def rename_session(session_id, name):
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET name = ? WHERE id = ?", (name, session_id)
        )


# --- Shots ------------------------------------------------------------------

def add_shot(session_id, x_px, y_px, x_norm, y_norm, dist_norm, ring, points):
    ts = _now()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO shots
                (session_id, ts, x_px, y_px, x_norm, y_norm, dist_norm, ring, points)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, ts, x_px, y_px, x_norm, y_norm, dist_norm, ring, points),
        )
        return cur.lastrowid


def get_shots(session_id):
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM shots WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def delete_last_shot(session_id):
    """Undo the most recent shot in a session (useful for false positives)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT id FROM shots WHERE session_id = ? ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if row:
            conn.execute("DELETE FROM shots WHERE id = ?", (row["id"],))
            return row["id"]
        return None
