"""Plain Python order lookup and address-update functions.

These helpers talk to MongoDB through ``brewnest.mongo_db``. They are not
LangChain tools yet, so they can be called and tested without an LLM.
"""

from __future__ import annotations

from typing import Any

from pymongo.collation import Collation
from pymongo.errors import PyMongoError

from brewnest.mongo_db import MongoDatabaseError, get_app_database

ADDRESS_CHANGE_STATUSES = ("placed", "packed")
CASE_INSENSITIVE = Collation(locale="en", strength=2)

CUSTOMER_FIELDS = {
    "_id": 0,
    "customer_id": 1,
    "name": 1,
    "email": 1,
    "phone": 1,
    "city": 1,
}
ORDER_FIELDS = {
    "_id": 0,
    "order_id": 1,
    "customer_id": 1,
    "status": 1,
    "order_date": 1,
    "delivered_date": 1,
    "total_amount": 1,
    "delivery_address": 1,
    "payment_method": 1,
}
ITEM_FIELDS = {
    "_id": 0,
    "id": 1,
    "order_id": 1,
    "product_name": 1,
    "qty": 1,
    "unit_price": 1,
}


def _public_document(document: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return a tool-safe copy of a MongoDB document."""
    if document is None:
        return None
    return {key: value for key, value in document.items() if key != "_id"}


def _result(
    ok: bool,
    message: str,
    data: dict[str, Any] | list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a consistent success or failure payload."""
    return {"ok": ok, "message": message, "data": data}


def _as_stripped_text(value: Any) -> str | None:
    """Return a stripped string, or None when the value is not a string."""
    if not isinstance(value, str):
        return None
    return value.strip()


def find_customer(identifier: str) -> dict[str, Any]:
    """Find one customer by name, email, or phone number.

    Args:
        identifier: Customer full name, email address, or phone number.

    Returns:
        A dictionary with ok, message, and data.
        If multiple customers match, additional identification is required.
    """

    lookup = _as_stripped_text(identifier)

    if lookup is None:
        return _result(
            False,
            "Customer name, email, or phone number must be a string."
        )

    if not lookup:
        return _result(
            False,
            "Please provide a customer name, email, or phone number."
        )

    try:
        rows = list(
            get_app_database().customers.find(
                {
                    "$or": [
                        {"email": lookup},
                        {"phone": lookup},
                        {"name": lookup},
                    ]
                },
                CUSTOMER_FIELDS,
            ).collation(CASE_INSENSITIVE).limit(2)
        )
    except (PyMongoError, MongoDatabaseError):
        return _result(
            False,
            "Could not look up the customer."
        )

    if not rows:
        return _result(
            False,
            f"No customer found for '{lookup}'."
        )

    if len(rows) > 1:
        return _result(
            False,
            "Multiple customers found. Please provide your "
            "registered email or phone number."
        )

    return _result(
        True,
        "Customer found.",
        _public_document(rows[0]),
    )


def get_orders_for_customer(customer_id: str) -> dict[str, Any]:
    """Return every order that belongs to one customer.

    Args:
        customer_id: The customer's ID, for example ``C001``.

    Returns:
        A dictionary with ``ok``, ``message``, and ``data``. On success,
        ``data`` contains ``customer_id`` and an ``orders`` list. If the
        customer exists but has no orders, ``ok`` is True and ``orders``
        is empty.
    """
    lookup = _as_stripped_text(customer_id)
    if lookup is None:
        return _result(False, "Customer ID must be a string.")
    if not lookup:
        return _result(False, "Please provide a customer ID.")

    try:
        database = get_app_database()
        customer = database.customers.find_one(
            {"customer_id": lookup},
            {"_id": 0, "customer_id": 1, "name": 1, "email": 1},
        )
        if customer is None:
            return _result(False, f"No customer found with ID '{lookup}'.")

        rows = list(
            database.orders.find(
                {"customer_id": lookup},
                ORDER_FIELDS,
            ).sort([("order_date", -1), ("order_id", -1)])
        )
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not fetch orders.")

    orders = [_public_document(row) for row in rows]
    payload = {
        "customer_id": lookup,
        "currency": "INR",
        "orders": orders,
    }
    if not orders:
        return _result(True, f"Customer '{lookup}' has no orders.", payload)
    return _result(True, f"Found {len(orders)} order(s) for customer '{lookup}'.", payload)


def get_order(order_id: str) -> dict[str, Any]:
    """Fetch one order, its customer, and its line items.

    Args:
        order_id: The order ID, for example ``BN1023``.

    Returns:
        A dictionary with ``ok``, ``message``, and ``data``. On success,
        ``data`` includes the order fields, a nested ``customer`` object,
        and an ``items`` list. If the order does not exist, ``ok`` is False.
    """
    lookup = _as_stripped_text(order_id)
    if lookup is None:
        return _result(False, "Order ID must be a string.")
    if not lookup:
        return _result(False, "Please provide an order ID.")

    try:
        database = get_app_database()
        order_row = database.orders.find_one({"order_id": lookup}, ORDER_FIELDS)
        if order_row is None:
            return _result(False, f"No order found with ID '{lookup}'.")

        customer_row = database.customers.find_one(
            {"customer_id": order_row["customer_id"]},
            CUSTOMER_FIELDS,
        )
        item_rows = list(
            database.order_items.find(
                {"order_id": lookup},
                ITEM_FIELDS,
            ).sort("id", 1)
        )
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not fetch the order.")

    order = _public_document(order_row) or {}
    order["currency"] = "INR"
    order["customer"] = _public_document(customer_row)
    order["items"] = [_public_document(row) for row in item_rows]
    return _result(True, f"Order '{lookup}' found.", order)


def update_delivery_address(order_id: str, new_address: str) -> dict[str, Any]:
    """Change an order's delivery address when its status still allows it.

    Address changes are allowed only for ``placed`` and ``packed`` orders.
    Orders that are ``shipped``, ``delivered``, or ``cancelled`` are refused.

    Args:
        order_id: The order ID to update.
        new_address: The replacement delivery address.

    Returns:
        A dictionary with ``ok``, ``message``, and ``data``. On success,
        ``data`` includes the order ID, status, and updated address.
    """
    lookup = _as_stripped_text(order_id)
    address = _as_stripped_text(new_address)
    if lookup is None:
        return _result(False, "Order ID must be a string.")
    if address is None:
        return _result(False, "New delivery address must be a string.")
    if not lookup:
        return _result(False, "Please provide an order ID.")
    if not address:
        return _result(False, "Please provide a new delivery address.")

    try:
        database = get_app_database()
        order_row = database.orders.find_one(
            {"order_id": lookup},
            {"_id": 0, "order_id": 1, "status": 1, "delivery_address": 1},
        )
        if order_row is None:
            return _result(False, f"No order found with ID '{lookup}'.")

        status = order_row["status"]
        if status not in ADDRESS_CHANGE_STATUSES:
            return _result(
                False,
                (
                    f"Cannot change the address for order '{lookup}' "
                    f"because its status is '{status}'. Address changes "
                    "are allowed only while the order is placed or packed."
                ),
                {
                    "order_id": lookup,
                    "status": status,
                    "delivery_address": order_row["delivery_address"],
                },
            )

        updated = database.orders.update_one(
            {
                "order_id": lookup,
                "status": {"$in": list(ADDRESS_CHANGE_STATUSES)},
            },
            {"$set": {"delivery_address": address}},
        )
        if updated.matched_count != 1:
            current = database.orders.find_one(
                {"order_id": lookup},
                {"_id": 0, "order_id": 1, "status": 1, "delivery_address": 1},
            )
            if current is None:
                return _result(False, f"No order found with ID '{lookup}'.")
            if current["status"] not in ADDRESS_CHANGE_STATUSES:
                return _result(
                    False,
                    (
                        f"Cannot change the address for order '{lookup}' "
                        f"because its status is '{current['status']}'. Address changes "
                        "are allowed only while the order is placed or packed."
                    ),
                    {
                        "order_id": lookup,
                        "status": current["status"],
                        "delivery_address": current["delivery_address"],
                    },
                )
            return _result(
                False,
                f"Address for order '{lookup}' was not updated.",
            )
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not update the delivery address.")

    return _result(
        True,
        f"Delivery address updated for order '{lookup}'.",
        {"order_id": lookup, "status": status, "delivery_address": address},
    )
