"""Tiny database layer that works with both SQLite (laptop) and Postgres (cloud).

All queries in the app use '?' placeholders and SQL that both databases accept
(INSERT ... ON CONFLICT, RETURNING id). For Postgres the '?' become '%s'.
"""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from . import config

IS_PG = config.DATABASE_URL.startswith(("postgres://", "postgresql://"))


class _PgConn:
    """Makes a psycopg connection look like sqlite3's (execute -> cursor, '?' params)."""

    def __init__(self):
        import psycopg
        from psycopg.rows import dict_row

        self._c = psycopg.connect(config.DATABASE_URL, row_factory=dict_row)

    def execute(self, sql, params=()):
        return self._c.execute(sql.replace("?", "%s"), params)

    def executescript(self, sql):
        self._c.execute(sql)

    def commit(self):
        self._c.commit()

    def rollback(self):
        self._c.rollback()

    def close(self):
        self._c.close()


def connect():
    if IS_PG:
        return _PgConn()
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def insert_id(c, sql, params) -> int:
    """Run an INSERT ... RETURNING id and give back the new id (works on both databases)."""
    row = c.execute(sql + " RETURNING id", params).fetchone()
    return row["id"]


def _ensure_column(c, table: str, column: str, pg_type: str, sqlite_type: str):
    if IS_PG:
        c.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {pg_type}")
    else:
        cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}")


def init_db():
    name = "schema_pg.sql" if IS_PG else "schema.sql"
    schema = (Path(__file__).parent / name).read_text()
    with tx() as c:
        c.executescript(schema)
        # Safe additive migrations for existing SQLite/Postgres databases.
        _ensure_column(c, "otps", "sent_at", "BIGINT NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(c, "bookings", "user_lat", "DOUBLE PRECISION", "REAL")
        _ensure_column(c, "bookings", "user_lng", "DOUBLE PRECISION", "REAL")
        _ensure_column(c, "bookings", "distance_km", "DOUBLE PRECISION", "REAL")
        # Bootstrap the first admin from the environment.
        c.execute(
            "INSERT INTO users (phone, name, role, created_at) VALUES (?, 'Station admin', 'admin', ?) "
            "ON CONFLICT (phone) DO UPDATE SET role = 'admin'",
            (config.ADMIN_PHONE, int(time.time())),
        )


def audit(c, actor_id, action, **detail):
    c.execute(
        "INSERT INTO audit_log (at, actor_id, action, detail) VALUES (?, ?, ?, ?)",
        (int(time.time()), actor_id, action, json.dumps(detail)),
    )
