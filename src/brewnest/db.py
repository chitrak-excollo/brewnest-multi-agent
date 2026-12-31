"""SQLite access for BrewNest mock order data.

The database file lives at ``data/orders.db`` relative to the project root.
Every connection enables foreign keys. Callers should close connections they open.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "orders.db"

ORDER_STATUSES = ("placed", "packed", "shipped", "delivered", "cancelled")

CREATE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    phone       TEXT,
    city        TEXT
);

CREATE TABLE IF NOT EXISTS orders (
    order_id         TEXT PRIMARY KEY,
    customer_id      TEXT NOT NULL REFERENCES customers(customer_id),
    status           TEXT NOT NULL
        CHECK (status IN ('placed', 'packed', 'shipped', 'delivered', 'cancelled')),
    order_date       TEXT NOT NULL,
    delivered_date   TEXT NULL,
    total_amount     INTEGER NOT NULL CHECK (total_amount >= 0),
    delivery_address TEXT NOT NULL,
    payment_method   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    id           INTEGER PRIMARY KEY,
    order_id     TEXT NOT NULL REFERENCES orders(order_id),
    product_name TEXT NOT NULL,
    qty          INTEGER NOT NULL CHECK (qty > 0),
    unit_price   INTEGER NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE IF NOT EXISTS refunds (
    refund_id   TEXT PRIMARY KEY,
    order_id    TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    amount      INTEGER NOT NULL CHECK (amount > 0),
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL,
    approved_by TEXT NULL,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id);
"""


class DatabaseError(Exception):
    """Raised when a SQLite operation fails."""


def get_db_path() -> Path:
    """Return the path to ``data/orders.db``."""
    return DB_PATH


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled."""
    path = Path(db_path) if db_path is not None else DB_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not open database at {path}: {exc}") from exc


def close_connection(conn: sqlite3.Connection | None) -> None:
    """Close a SQLite connection if it is open."""
    if conn is None:
        return
    try:
        conn.close()
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not close database connection: {exc}") from exc


def create_tables(conn: sqlite3.Connection) -> None:
    """Create the four order tables and supporting indexes if they do not exist."""
    try:
        conn.executescript(CREATE_TABLES_SQL)
        conn.commit()
    except sqlite3.Error as exc:
        conn.rollback()
        raise DatabaseError(f"Could not create tables: {exc}") from exc


def init_db(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open the database, create tables if needed, and return the connection.

    The caller must close the returned connection with :func:`close_connection`.
    """
    conn = get_connection(db_path)
    create_tables(conn)
    return conn


@contextmanager
def db_session(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Yield an initialized connection, then commit or roll back and close it."""
    conn = init_db(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        close_connection(conn)
