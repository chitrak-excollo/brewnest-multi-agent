"""MongoDB order-tool checks against an isolated test database."""

from __future__ import annotations

import pytest

from brewnest.mongo_db import MongoDatabaseError
from brewnest.tools.order_tools import (
    find_customer,
    get_order,
    get_orders_for_customer,
    update_delivery_address,
)
from mongo_helpers import seed_order_tool_fixtures


@pytest.fixture
def order_db(mongo_test_db):
    seed_order_tool_fixtures(mongo_test_db)
    return mongo_test_db


def _assert_structured(result: dict) -> None:
    assert set(result) >= {"ok", "message", "data"}
    assert isinstance(result["ok"], bool)
    assert isinstance(result["message"], str)
    payload = result["data"]
    if isinstance(payload, dict):
        assert "_id" not in payload


def test_customer_search_by_name(order_db) -> None:
    result = find_customer("Asha Rao")
    _assert_structured(result)
    assert result["ok"] is True
    assert result["data"]["customer_id"] == "C001"
    assert result["data"]["name"] == "Asha Rao"


def test_customer_search_is_case_insensitive(order_db) -> None:
    by_name = find_customer("asha rao")
    by_email = find_customer("ASHA.RAO@EXAMPLE.COM")
    assert by_name["ok"] is True
    assert by_email["ok"] is True
    assert by_name["data"]["customer_id"] == "C001"
    assert by_email["data"]["customer_id"] == "C001"


def test_customer_search_by_email(order_db) -> None:
    result = find_customer("rohan.mehta@example.com")
    assert result["ok"] is True
    assert result["data"]["customer_id"] == "C002"


def test_customer_search_by_phone(order_db) -> None:
    result = find_customer("9876500001")
    assert result["ok"] is True
    assert result["data"]["customer_id"] == "C001"


def test_duplicate_customer_names_are_rejected(order_db) -> None:
    result = find_customer("Alex Duplicate")
    _assert_structured(result)
    assert result["ok"] is False
    assert "Multiple customers found" in result["message"]
    assert result["data"] is None


@pytest.mark.parametrize("identifier", [None, 123, "", "   ", "Unknown Person"])
def test_invalid_customer_identifiers(order_db, identifier) -> None:
    result = find_customer(identifier)
    _assert_structured(result)
    assert result["ok"] is False


def test_customer_order_history(order_db) -> None:
    result = get_orders_for_customer("C001")
    _assert_structured(result)
    assert result["ok"] is True
    assert result["data"]["currency"] == "INR"
    order_ids = [row["order_id"] for row in result["data"]["orders"]]
    assert order_ids == ["BN2001", "BN2002"]
    assert all("_id" not in row for row in result["data"]["orders"])


def test_customer_with_no_orders(order_db) -> None:
    result = get_orders_for_customer("C099")
    assert result["ok"] is True
    assert result["data"]["orders"] == []


def test_order_details_and_items(order_db) -> None:
    result = get_order("BN2003")
    _assert_structured(result)
    assert result["ok"] is True
    assert result["data"]["currency"] == "INR"
    assert result["data"]["customer"]["customer_id"] == "C002"
    assert result["data"]["items"][0]["product_name"] == "BrewNest Dark Roast Beans 250g"
    assert "_id" not in result["data"]["customer"]
    assert all("_id" not in item for item in result["data"]["items"])


@pytest.mark.parametrize("order_id", [None, 1003, "", "BN9999"])
def test_invalid_order_ids(order_db, order_id) -> None:
    result = get_order(order_id)
    _assert_structured(result)
    assert result["ok"] is False


def test_address_change_for_placed_order(order_db) -> None:
    new_address = "99 Test Road, Pune 411001"
    result = update_delivery_address("BN2001", new_address)
    assert result["ok"] is True
    assert result["data"]["delivery_address"] == new_address
    stored = order_db.orders.find_one({"order_id": "BN2001"})
    assert stored["delivery_address"] == new_address


def test_address_change_for_packed_order(order_db) -> None:
    new_address = "88 Test Road, Pune 411001"
    result = update_delivery_address("BN2002", new_address)
    assert result["ok"] is True
    stored = order_db.orders.find_one({"order_id": "BN2002"})
    assert stored["delivery_address"] == new_address


@pytest.mark.parametrize(
    ("order_id", "status"),
    [("BN2003", "shipped"), ("BN2004", "delivered"), ("BN2005", "cancelled")],
)
def test_address_change_rejected_for_ineligible_status(order_db, order_id, status) -> None:
    original = order_db.orders.find_one({"order_id": order_id})["delivery_address"]
    result = update_delivery_address(order_id, "1 Blocked Street")
    assert result["ok"] is False
    assert result["data"]["status"] == status
    stored = order_db.orders.find_one({"order_id": order_id})
    assert stored["delivery_address"] == original


def test_database_connection_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_connection():
        raise MongoDatabaseError("Could not connect to MongoDB.")

    monkeypatch.setattr(
        "brewnest.tools.order_tools.get_app_database",
        fail_connection,
    )

    lookup = find_customer("Asha Rao")
    history = get_orders_for_customer("C001")
    order = get_order("BN2001")
    address = update_delivery_address("BN2001", "1 Test Street")

    for result in (lookup, history, order, address):
        assert result["ok"] is False
        assert "Mongo" not in result["message"]
        assert "mongodb" not in result["message"].lower()
