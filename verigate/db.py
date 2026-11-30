import os
import sqlite3
from contextlib import closing
from contextvars import ContextVar
from datetime import datetime, timezone

from verigate.fixtures import SEED_ORDERS


db_path_override: ContextVar[str | None] = ContextVar("verigate_db_override", default=None)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    total_paise INTEGER NOT NULL,
    refunded_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refund_intents (
    intent_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    reason TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    approved_params_hash TEXT,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL,
    provider_receipt_id TEXT,
    last_error TEXT,
    parser_source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    provider_idempotent INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS provider_refunds (
    receipt_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    order_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS execution_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection() -> sqlite3.Connection:
    db_path = db_path_override.get()
    if db_path is None:
        db_path = os.environ.get("VERIGATE_DB_PATH", "./verigate.db")
    conn = sqlite3.connect(
        db_path, timeout=10.0, isolation_level=None, check_same_thread=False
    )
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    except Exception:
        conn.close()
        raise
    return conn


def _seed_orders(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO orders (order_id, customer_name, total_paise, refunded_paise, currency, status)
        VALUES (:order_id, :customer_name, :total_paise, :refunded_paise, :currency, :status)
        ON CONFLICT(order_id) DO NOTHING
        """,
        SEED_ORDERS,
    )


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(refund_intents)")}
    if "provider_idempotent" not in columns:
        conn.execute(
            "ALTER TABLE refund_intents ADD COLUMN provider_idempotent INTEGER NOT NULL DEFAULT 1"
        )


def init_db(seed: bool = True) -> None:
    with closing(get_connection()) as conn, conn:
        _init_schema(conn)
        if seed:
            _seed_orders(conn)


def reset_db() -> None:
    with closing(get_connection()) as conn, conn:
        _init_schema(conn)
        conn.execute("DELETE FROM execution_events")
        conn.execute("DELETE FROM provider_refunds")
        conn.execute("DELETE FROM refund_intents")
        conn.execute("DELETE FROM orders")
        conn.execute("DELETE FROM sqlite_sequence WHERE name = 'execution_events'")
        _seed_orders(conn)
