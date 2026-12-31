"""Seed the BrewNest application database in MongoDB.

This script reuses the mock customers, orders, items and refunds from
``scripts/seed_db.py``. It upserts records with ``$setOnInsert`` so a second
run does not create duplicates or overwrite existing documents.

Application data is stored in ``MONGODB_APP_DB_NAME`` (default ``brewnest``).
LangGraph checkpoints stay in ``MONGODB_DB_NAME`` (default
``brewnest_checkpointing``). This script does not run during app startup.
"""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv
from pymongo import ASCENDING, MongoClient
from pymongo.errors import PyMongoError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
for path in (SRC_DIR, SCRIPTS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from brewnest.config import (
    MONGODB_APP_DB_NAME,
    MONGODB_DB_NAME,
    MONGODB_URI,
    PROJECT_ROOT as CONFIG_ROOT,
)
from seed_db import (
    ADDRESSES,
    CUSTOMERS,
    ORDERS,
    REFUNDS,
    iso,
    iso_ts,
    order_total,
)

EXPECTED_CUSTOMERS = 20
EXPECTED_ORDERS = 50
EXPECTED_ORDER_ITEMS = 64
EXPECTED_REFUNDS = 2


def redact_error(exc: Exception) -> str:
    """Return an error message that never includes the MongoDB URI."""
    message = str(exc)
    if MONGODB_URI:
        message = message.replace(MONGODB_URI, "***")
    return message or type(exc).__name__


def build_seed_documents() -> dict[str, list[dict]]:
    """Build MongoDB documents from the existing SQLite seed values."""
    customers = [
        {
            "customer_id": customer_id,
            "name": name,
            "email": email,
            "phone": phone,
            "city": city,
        }
        for customer_id, name, email, phone, city in CUSTOMERS
    ]

    orders = []
    order_items = []
    for order_id, customer_id, status, order_days, delivered_days, payment, items in ORDERS:
        orders.append(
            {
                "order_id": order_id,
                "customer_id": customer_id,
                "status": status,
                "order_date": iso(order_days),
                "delivered_date": iso(delivered_days) if delivered_days is not None else None,
                "total_amount": order_total(items),
                "delivery_address": ADDRESSES[customer_id],
                "payment_method": payment,
            }
        )
        for index, (product_name, qty, unit_price) in enumerate(items, start=1):
            order_items.append(
                {
                    "id": f"{order_id}-{index:02d}",
                    "order_id": order_id,
                    "product_name": product_name,
                    "qty": qty,
                    "unit_price": unit_price,
                }
            )

    refunds = [
        {
            "refund_id": refund_id,
            "order_id": order_id,
            "amount": amount,
            "reason": reason,
            "status": status,
            "approved_by": approved_by,
            "created_at": iso_ts(days_ago),
        }
        for refund_id, order_id, amount, reason, status, approved_by, days_ago in REFUNDS
    ]

    return {
        "customers": customers,
        "orders": orders,
        "order_items": order_items,
        "refunds": refunds,
    }


def validate_seed_data(documents: dict[str, list[dict]]) -> None:
    """Check counts and relationships before any MongoDB write."""
    customers = documents["customers"]
    orders = documents["orders"]
    order_items = documents["order_items"]
    refunds = documents["refunds"]

    if len(customers) != EXPECTED_CUSTOMERS:
        raise ValueError(f"Expected {EXPECTED_CUSTOMERS} customers, found {len(customers)}")
    if len(orders) != EXPECTED_ORDERS:
        raise ValueError(f"Expected {EXPECTED_ORDERS} orders, found {len(orders)}")
    if len(order_items) != EXPECTED_ORDER_ITEMS:
        raise ValueError(
            f"Expected {EXPECTED_ORDER_ITEMS} order items, found {len(order_items)}"
        )
    if len(refunds) != EXPECTED_REFUNDS:
        raise ValueError(f"Expected {EXPECTED_REFUNDS} refunds, found {len(refunds)}")

    customer_ids = {row["customer_id"] for row in customers}
    emails = [row["email"] for row in customers]
    order_ids = {row["order_id"] for row in orders}
    item_ids = [row["id"] for row in order_items]
    refund_ids = [row["refund_id"] for row in refunds]
    refund_order_ids = [row["order_id"] for row in refunds]

    if len(customer_ids) != len(customers):
        raise ValueError("Customer IDs must be unique")
    if len(set(emails)) != len(emails):
        raise ValueError("Customer emails must be unique")
    if len(order_ids) != len(orders):
        raise ValueError("Order IDs must be unique")
    if len(set(item_ids)) != len(item_ids):
        raise ValueError("Order item IDs must be unique")
    if len(set(refund_ids)) != len(refunds):
        raise ValueError("Refund IDs must be unique")
    if len(set(refund_order_ids)) != len(refund_order_ids):
        raise ValueError("Each order can have only one refund record")

    missing_customers = sorted(
        {row["customer_id"] for row in orders} - customer_ids
    )
    if missing_customers:
        raise ValueError(f"Orders reference unknown customers: {missing_customers}")

    missing_item_orders = sorted(
        {row["order_id"] for row in order_items} - order_ids
    )
    if missing_item_orders:
        raise ValueError(f"Order items reference unknown orders: {missing_item_orders}")

    missing_refund_orders = sorted(set(refund_order_ids) - order_ids)
    if missing_refund_orders:
        raise ValueError(f"Refunds reference unknown orders: {missing_refund_orders}")

    totals = {row["order_id"]: row["total_amount"] for row in orders}
    for refund in refunds:
        if refund["amount"] != totals[refund["order_id"]]:
            raise ValueError(
                f"Refund {refund['refund_id']} amount does not match order total"
            )
        if refund["amount"] <= 0:
            raise ValueError(f"Refund {refund['refund_id']} amount must be in INR and > 0")


def ensure_indexes(db) -> None:
    """Create lookup and uniqueness indexes used by the application data."""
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


def upsert_documents(collection, documents: list[dict], key: str) -> None:
    """Insert new documents only. Existing records are left unchanged."""
    for document in documents:
        collection.update_one(
            {key: document[key]},
            {"$setOnInsert": document},
            upsert=True,
        )


def print_summary(db, success: bool) -> None:
    """Print collection counts and order status totals."""
    print(f"Database: {db.name}")
    print(f"Checkpoint database: {MONGODB_DB_NAME}")
    print(f"Customers: {db.customers.count_documents({})}")
    print(f"Orders: {db.orders.count_documents({})}")
    print(f"Order items: {db.order_items.count_documents({})}")
    print(f"Refunds: {db.refunds.count_documents({})}")
    print("Order statuses:")
    for row in db.orders.aggregate(
        [
            {"$group": {"_id": "$status", "count": {"$sum": 1}}},
            {"$sort": {"_id": 1}},
        ]
    ):
        print(f"  {row['_id']}: {row['count']}")
    print(f"Seeding status: {'success' if success else 'failure'}")


def seed() -> None:
    load_dotenv(CONFIG_ROOT / ".env")

    if not MONGODB_URI:
        print("Seeding status: failure")
        raise SystemExit("MONGODB_URI is missing.")

    documents = build_seed_documents()
    validate_seed_data(documents)

    client = None
    try:
        client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        client.admin.command("ping")
        db = client[MONGODB_APP_DB_NAME]

        ensure_indexes(db)
        upsert_documents(db.customers, documents["customers"], "customer_id")
        upsert_documents(db.orders, documents["orders"], "order_id")
        upsert_documents(db.order_items, documents["order_items"], "id")
        upsert_documents(db.refunds, documents["refunds"], "refund_id")
        print_summary(db, success=True)
    except (PyMongoError, ValueError) as exc:
        print("Seeding status: failure")
        raise SystemExit(f"MongoDB seeding failed: {redact_error(exc)}") from exc
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    seed()
