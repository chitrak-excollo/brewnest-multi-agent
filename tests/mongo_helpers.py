"""Helpers for isolated MongoDB application-data tests."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

from brewnest.mongo_db import ensure_app_indexes

TEST_APP_DB_NAME = "brewnest_pytest"
PRODUCTION_APP_DB_NAME = "brewnest"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from seed_mongodb import build_seed_documents  # noqa: E402

CUSTOMERS = [
    {
        "customer_id": "C001",
        "name": "Asha Rao",
        "email": "asha.rao@example.com",
        "phone": "9876500001",
        "city": "Pune",
    },
    {
        "customer_id": "C002",
        "name": "Rohan Mehta",
        "email": "rohan.mehta@example.com",
        "phone": "9876500002",
        "city": "Mumbai",
    },
    {
        "customer_id": "C090",
        "name": "Alex Duplicate",
        "email": "alex.one@example.com",
        "phone": "9876500090",
        "city": "Pune",
    },
    {
        "customer_id": "C091",
        "name": "Alex Duplicate",
        "email": "alex.two@example.com",
        "phone": "9876500091",
        "city": "Mumbai",
    },
    {
        "customer_id": "C099",
        "name": "No Orders",
        "email": "no.orders@example.com",
        "phone": "9876500099",
        "city": "Delhi",
    },
]

ORDERS = [
    {
        "order_id": "BN2001",
        "customer_id": "C001",
        "status": "placed",
        "order_date": "2026-12-30",
        "delivered_date": None,
        "total_amount": 499,
        "delivery_address": "12 Sample Street, Pune 411038",
        "payment_method": "UPI",
    },
    {
        "order_id": "BN2002",
        "customer_id": "C001",
        "status": "packed",
        "order_date": "2026-12-29",
        "delivered_date": None,
        "total_amount": 349,
        "delivery_address": "12 Sample Street, Pune 411038",
        "payment_method": "card",
    },
    {
        "order_id": "BN2003",
        "customer_id": "C002",
        "status": "shipped",
        "order_date": "2026-12-28",
        "delivered_date": None,
        "total_amount": 1098,
        "delivery_address": "44 Marine Drive, Mumbai 400020",
        "payment_method": "UPI",
    },
    {
        "order_id": "BN2004",
        "customer_id": "C002",
        "status": "delivered",
        "order_date": "2026-12-20",
        "delivered_date": "2026-12-24",
        "total_amount": 549,
        "delivery_address": "44 Marine Drive, Mumbai 400020",
        "payment_method": "COD",
    },
    {
        "order_id": "BN2005",
        "customer_id": "C002",
        "status": "cancelled",
        "order_date": "2026-12-18",
        "delivered_date": None,
        "total_amount": 399,
        "delivery_address": "44 Marine Drive, Mumbai 400020",
        "payment_method": "UPI",
    },
]

ORDER_ITEMS = [
    {
        "id": "BN2001-01",
        "order_id": "BN2001",
        "product_name": "BrewNest House Blend 250g",
        "qty": 1,
        "unit_price": 499,
    },
    {
        "id": "BN2003-01",
        "order_id": "BN2003",
        "product_name": "BrewNest Dark Roast Beans 250g",
        "qty": 2,
        "unit_price": 549,
    },
]


def seed_order_tool_fixtures(database) -> None:
    """Insert isolated order-tool documents into a test database."""
    ensure_app_indexes(database)
    database.customers.delete_many({})
    database.orders.delete_many({})
    database.order_items.delete_many({})
    database.refunds.delete_many({})
    database.conversation_owners.delete_many({})
    database.customers.insert_many(CUSTOMERS)
    database.orders.insert_many(ORDERS)
    database.order_items.insert_many(ORDER_ITEMS)


def seed_full_app_fixtures(database) -> None:
    """Insert the full mock catalog into an isolated MongoDB database."""
    ensure_app_indexes(database)
    documents = build_seed_documents()
    for collection_name in (
        "customers",
        "orders",
        "order_items",
        "refunds",
        "conversation_owners",
    ):
        database[collection_name].delete_many({})
    database.customers.insert_many(documents["customers"])
    database.orders.insert_many(documents["orders"])
    database.order_items.insert_many(documents["order_items"])
    database.refunds.insert_many(documents["refunds"])


def refresh_refund_window_orders(database) -> None:
    """Keep named refund-window orders valid relative to today."""
    today = date.today()
    updates = {
        "BN1031": 3,
        "BN1032": 2,
        "BN1033": 12,
    }
    for order_id, days_ago in updates.items():
        database.orders.update_one(
            {"order_id": order_id},
            {"$set": {"delivered_date": (today - timedelta(days=days_ago)).isoformat()}},
        )
    database.refunds.delete_many({"order_id": {"$in": ["BN1031", "BN1032"]}})
