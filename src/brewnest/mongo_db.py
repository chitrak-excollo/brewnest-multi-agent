"""MongoDB access for BrewNest application data.

Customers, orders, order items and refunds live in ``MONGODB_APP_DB_NAME``.
LangGraph checkpoints stay in the separate ``MONGODB_DB_NAME`` database.
This module reuses one pooled ``MongoClient`` for the process lifetime.
"""

from __future__ import annotations

from typing import Any

from pymongo import ASCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brewnest.config import MONGODB_APP_DB_NAME, MONGODB_DB_NAME, MONGODB_URI

_client: MongoClient | None = None
_database_override: Database | None = None


class MongoDatabaseError(Exception):
    """Raised when the application MongoDB connection cannot be used."""


def _require_uri() -> str:
    if not isinstance(MONGODB_URI, str) or not MONGODB_URI.strip():
        raise MongoDatabaseError("MongoDB is not configured.")
    return MONGODB_URI.strip()


def get_mongo_client() -> MongoClient:
    """Return the shared MongoClient, creating it on first use."""
    global _client

    if _client is not None:
        return _client

    uri = _require_uri()
    client: MongoClient | None = None
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        client.admin.command("ping")
    except PyMongoError as exc:
        if client is not None:
            client.close()
        raise MongoDatabaseError("Could not connect to MongoDB.") from exc

    _client = client
    return _client


def get_app_database() -> Database:
    """Return the BrewNest application database."""
    if _database_override is not None:
        return _database_override

    client = get_mongo_client()
    try:
        return client[MONGODB_APP_DB_NAME]
    except PyMongoError as exc:
        raise MongoDatabaseError("Could not open the application database.") from exc


def ensure_app_indexes(database: Database | None = None) -> None:
    """Create uniqueness indexes required by the application collections."""
    db = database if database is not None else get_app_database()
    db.customers.create_index([("customer_id", ASCENDING)], unique=True, name="uniq_customer_id")
    db.customers.create_index([("email", ASCENDING)], unique=True, name="uniq_customer_email")
    db.customers.create_index([("name", ASCENDING)], name="idx_customer_name")
    db.customers.create_index([("phone", ASCENDING)], name="idx_customer_phone")
    db.orders.create_index([("order_id", ASCENDING)], unique=True, name="uniq_order_id")
    db.orders.create_index([("customer_id", ASCENDING)], name="idx_order_customer_id")
    db.orders.create_index([("status", ASCENDING)], name="idx_order_status")
    db.order_items.create_index([("id", ASCENDING)], unique=True, name="uniq_order_item_id")
    db.order_items.create_index([("order_id", ASCENDING)], name="idx_order_item_order_id")
    db.refunds.create_index([("refund_id", ASCENDING)], unique=True, name="uniq_refund_id")
    db.refunds.create_index([("order_id", ASCENDING)], unique=True, name="uniq_refund_order_id")
    db.refunds.create_index([("status", ASCENDING)], name="idx_refund_status")
    db.conversation_owners.create_index(
        [("thread_id", ASCENDING)],
        unique=True,
        name="uniq_conversation_thread_id",
    )


def ping_app_database() -> dict[str, Any]:
    """Verify MongoDB connectivity and return non-secret status details."""
    client = get_mongo_client()
    client.admin.command("ping")
    database = get_app_database()
    return {
        "ok": True,
        "database": database.name,
        "checkpoint_database_separate": database.name != MONGODB_DB_NAME,
    }


def override_app_database(database: Database | None) -> None:
    """Point application reads and writes at a test database."""
    global _database_override
    _database_override = database


def close_mongo_client() -> None:
    """Close the shared MongoClient if it is open."""
    global _client
    if _client is None:
        return
    _client.close()
    _client = None
