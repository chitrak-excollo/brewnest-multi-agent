"""Plain Python refund eligibility, amount, approval and issue functions.

These helpers talk to MongoDB through ``brewnest.mongo_db``. They are not
LangChain tools yet, so they can be called and tested without an LLM.
Approval pausing with ``interrupt()`` belongs to the later graph layer;
this module only records and enforces refund rules in the database.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from pymongo.errors import DuplicateKeyError, PyMongoError

from brewnest.mongo_db import MongoDatabaseError, get_app_database
from brewnest.tools.order_tools import get_order

REFUND_WINDOW_DAYS = 7
APPROVAL_THRESHOLD_RUPEES = 2000

STATUS_AWAITING_APPROVAL = "awaiting_approval"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_ISSUED = "issued"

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
REFUND_FIELDS = {
    "_id": 0,
    "refund_id": 1,
    "order_id": 1,
    "amount": 1,
    "reason": 1,
    "status": 1,
    "approved_by": 1,
    "created_at": 1,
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


def _parse_iso_date(value: str | None) -> date | None:
    """Parse an ISO date string, returning None when it is missing or invalid."""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _days_since_delivery(delivered_date: str | None) -> int | None:
    """Return whole days since delivery, or None when the date cannot be used."""
    parsed = _parse_iso_date(delivered_date)
    if parsed is None:
        return None
    return (date.today() - parsed).days


def _needs_approval(amount: int) -> bool:
    """Return True when a refund is strictly above the approval threshold."""
    return amount > APPROVAL_THRESHOLD_RUPEES


def _approval_complete(refund: dict[str, Any]) -> bool:
    """Return True when a high-value refund is approved by a named reviewer.

    Both ``status == "approved"`` and a non-empty ``approved_by`` value are
    required. Status alone is not enough.
    """
    approved_by = refund.get("approved_by")
    if not isinstance(approved_by, str) or not approved_by.strip():
        return False
    return refund.get("status") == STATUS_APPROVED


def _fetch_order_row(order_id: str) -> dict[str, Any] | None:
    """Load the order fields needed for refund safety checks."""
    document = get_app_database().orders.find_one({"order_id": order_id}, ORDER_FIELDS)
    return _public_document(document)


def _fetch_refund_for_order(order_id: str) -> dict[str, Any] | None:
    """Load the refund document for an order, if one exists."""
    document = get_app_database().refunds.find_one({"order_id": order_id}, REFUND_FIELDS)
    return _public_document(document)


def _fetch_refund(refund_id: str) -> dict[str, Any] | None:
    """Load one refund document by ID."""
    document = get_app_database().refunds.find_one({"refund_id": refund_id}, REFUND_FIELDS)
    return _public_document(document)


def _new_refund_id() -> str:
    """Create a refund ID that is not already stored."""
    database = get_app_database()
    for _ in range(8):
        refund_id = f"R{uuid.uuid4().hex[:10].upper()}"
        exists = database.refunds.find_one({"refund_id": refund_id}, {"_id": 1})
        if exists is None:
            return refund_id
    raise MongoDatabaseError("Could not allocate a unique refund ID.")


def _eligibility_from_order(
    order: dict[str, Any],
    existing_refund: dict[str, Any] | None,
    *,
    ignore_refund_id: str | None = None,
) -> dict[str, Any]:
    """Apply refund eligibility rules to an order and any existing refund row."""
    order_id = order["order_id"]
    payload = {
        "order_id": order_id,
        "status": order["status"],
        "delivered_date": order["delivered_date"],
        "total_amount": order["total_amount"],
        "eligible": False,
        "days_since_delivery": _days_since_delivery(order["delivered_date"]),
        "existing_refund": existing_refund,
    }

    if existing_refund is not None and existing_refund["refund_id"] != ignore_refund_id:
        refund_status = existing_refund["status"]
        if refund_status == STATUS_ISSUED:
            message = f"Order '{order_id}' already has an issued refund."
        else:
            message = (
                f"Order '{order_id}' already has a refund record "
                f"with status '{refund_status}'."
            )
        return _result(False, message, payload)

    if order["status"] != "delivered":
        return _result(
            False,
            (
                f"Order '{order_id}' is not eligible for a refund because "
                f"its status is '{order['status']}'. Only delivered orders can be refunded."
            ),
            payload,
        )

    days = payload["days_since_delivery"]
    if days is None:
        return _result(
            False,
            f"Order '{order_id}' is not eligible because it has no valid delivery date.",
            payload,
        )
    if days < 0:
        return _result(
            False,
            f"Order '{order_id}' is not eligible because its delivery date is in the future.",
            payload,
        )
    if days > REFUND_WINDOW_DAYS:
        return _result(
            False,
            (
                f"Order '{order_id}' is not eligible because it was delivered "
                f"{days} days ago, which is outside the {REFUND_WINDOW_DAYS}-day refund window."
            ),
            payload,
        )

    payload["eligible"] = True
    return _result(True, f"Order '{order_id}' is eligible for a refund.", payload)


def check_refund_eligibility(order_id: str) -> dict[str, Any]:
    """Decide whether an order can receive a new refund.

    An order is eligible only when it exists, is delivered, was delivered
    within the last 7 days, and does not already have a refund record.

    Args:
        order_id: The order ID, for example ``BN1031``.

    Returns:
        A dictionary with ``ok``, ``message``, and ``data``. ``ok`` is True
        only when the order is eligible.
    """
    lookup = _as_stripped_text(order_id)
    if lookup is None:
        return _result(False, "Order ID must be a string.")
    if not lookup:
        return _result(False, "Please provide an order ID.")

    order_result = get_order(lookup)
    if not order_result["ok"]:
        return order_result

    try:
        existing_refund = _fetch_refund_for_order(lookup)
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not check refund eligibility.")

    return _eligibility_from_order(order_result["data"], existing_refund)


def calculate_refund(order_id: str) -> dict[str, Any]:
    """Calculate the refundable amount for an eligible order.

    The amount is the order's stored ``total_amount``. Ineligible orders
    are refused and no amount is returned as payable.

    Args:
        order_id: The order ID to price.

    Returns:
        A dictionary with ``ok``, ``message``, and ``data``. On success,
        ``data`` includes ``amount``, ``needs_approval``, and order details.
    """
    eligibility = check_refund_eligibility(order_id)
    if not eligibility["ok"]:
        return eligibility

    order_result = get_order(order_id)
    if not order_result["ok"]:
        return order_result

    order = order_result["data"]
    amount = int(order["total_amount"])
    if amount <= 0:
        return _result(
            False,
            f"Order '{order['order_id']}' has no refundable amount.",
            eligibility["data"],
        )

    data = {
        "order_id": order["order_id"],
        "amount": amount,
        "needs_approval": _needs_approval(amount),
        "status": order["status"],
        "delivered_date": order["delivered_date"],
        "total_amount": order["total_amount"],
        "payment_method": order["payment_method"],
        "customer_id": order["customer_id"],
        "items": order["items"],
    }
    return _result(
        True,
        f"Refund amount for order '{order['order_id']}' is ₹{amount}.",
        data,
    )


def request_refund_approval(
    order_id: str,
    reason: str,
    *,
    expected_amount: int | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create a refund record without issuing the refund."""

    lookup = _as_stripped_text(order_id)
    cleaned_reason = _as_stripped_text(reason)

    if not lookup:
        return _result(False, "Please provide a valid order ID.")

    if not cleaned_reason:
        return _result(False, "Please provide a refund reason.")

    if request_id is not None:
        if not isinstance(request_id, str) or not request_id.strip():
            return _result(False, "Invalid refund request ID.")

        request_id = request_id.strip()

    if expected_amount is not None:
        if type(expected_amount) is not int or expected_amount <= 0:
            return _result(False, "Invalid expected refund amount.")

    try:
        database = get_app_database()
        order = _fetch_order_row(lookup)

        if order is None:
            return _result(
                False,
                f"No order found with ID '{lookup}'."
            )

        existing = _fetch_refund_for_order(lookup)

        # Allow a safe retry of the same internal request.
        if existing is not None:

            if (
                request_id is not None
                and existing["refund_id"] == request_id
                and existing["reason"] == cleaned_reason
                and existing["amount"] == expected_amount
            ):
                existing["needs_approval"] = _needs_approval(
                    existing["amount"]
                )

                return _result(
                    True,
                    "Existing refund request recovered.",
                    existing,
                )

            return _result(
                False,
                f"Order '{lookup}' already has a refund record.",
                existing,
            )

        eligibility = _eligibility_from_order(
            order,
            existing,
        )

        if not eligibility["ok"]:
            return eligibility

        amount = int(order["total_amount"])

        if amount <= 0:
            return _result(
                False,
                "Order has no refundable amount."
            )

        # Ensure the confirmed amount has not changed.
        if (
            expected_amount is not None
            and amount != expected_amount
        ):
            return _result(
                False,
                "Refund amount has changed. "
                "Please confirm the refund again."
            )

        needs_approval = _needs_approval(amount)

        status = (
            STATUS_AWAITING_APPROVAL
            if needs_approval
            else STATUS_APPROVED
        )

        refund_id = request_id or _new_refund_id()

        created_at = datetime.now().isoformat(
            timespec="seconds"
        )

        document = {
            "refund_id": refund_id,
            "order_id": lookup,
            "amount": amount,
            "reason": cleaned_reason,
            "status": status,
            "approved_by": None,
            "created_at": created_at,
        }

        try:
            database.refunds.insert_one(document)
        except DuplicateKeyError:
            raced = _fetch_refund_for_order(lookup)
            if (
                raced is not None
                and request_id is not None
                and raced["refund_id"] == request_id
                and raced["reason"] == cleaned_reason
                and raced["amount"] == expected_amount
            ):
                raced["needs_approval"] = _needs_approval(raced["amount"])
                return _result(
                    True,
                    "Existing refund request recovered.",
                    raced,
                )
            if raced is not None:
                return _result(
                    False,
                    f"Order '{lookup}' already has a refund record.",
                    raced,
                )
            return _result(
                False,
                "Refund request conflicts with an existing record."
            )

        stored = _fetch_refund(refund_id)

        if stored is None:
            raise MongoDatabaseError(
                "Unable to retrieve created refund."
            )

        stored["needs_approval"] = needs_approval

    except (PyMongoError, MongoDatabaseError):
        return _result(
            False,
            "Could not store the refund request."
        )

    message = (
        f"Refund of ₹{amount} requires human approval."
        if needs_approval
        else f"Refund of ₹{amount} is ready to issue."
    )

    return _result(
        True,
        message,
        stored,
    )


def issue_refund(refund_id: str) -> dict[str, Any]:
    """Issue a stored refund after rechecking eligibility and approval.

    Refunds above ₹2,000 are issued only when the refund row is
    ``approved`` and ``approved_by`` is recorded. The order must still be
    delivered, inside the 7-day window, and not already refunded. This
    function never skips the approval rule.

    Args:
        refund_id: The refund record ID created earlier.

    Returns:
        A dictionary with ``ok``, ``message``, and ``data`` for the issued
        refund, or a structured refusal.
    """
    lookup = _as_stripped_text(refund_id)
    if lookup is None:
        return _result(False, "Refund ID must be a string.")
    if not lookup:
        return _result(False, "Please provide a refund ID.")

    try:
        refund = _fetch_refund(lookup)
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not load the refund.")

    if refund is None:
        return _result(False, f"No refund found with ID '{lookup}'.")
    if refund["status"] == STATUS_ISSUED:
        return _result(False, f"Refund '{lookup}' has already been issued.", refund)
    if refund["status"] == STATUS_REJECTED:
        return _result(False, f"Refund '{lookup}' was rejected and cannot be issued.", refund)

    order_result = get_order(refund["order_id"])
    if not order_result["ok"]:
        return order_result

    try:
        existing_refund = _fetch_refund_for_order(refund["order_id"])
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not recheck refund eligibility.")

    eligibility = _eligibility_from_order(
        order_result["data"],
        existing_refund,
        ignore_refund_id=lookup,
    )
    if not eligibility["ok"]:
        return eligibility

    order_amount = int(order_result["data"]["total_amount"])
    refund_amount = int(refund["amount"])
    if refund_amount != order_amount:
        return _result(
            False,
            (
                f"Refund '{lookup}' cannot be issued because its amount "
                f"₹{refund_amount} does not match the order total ₹{order_amount}."
            ),
            refund,
        )

    # Recheck the threshold in code. Approval is required above ₹2,000.
    if _needs_approval(refund_amount) and not _approval_complete(refund):
        return _result(
            False,
            (
                f"Refund '{lookup}' of ₹{refund_amount} cannot be issued "
                "without recorded approval."
            ),
            refund,
        )

    try:
        current = _fetch_refund(lookup)
        if current is None:
            return _result(False, f"No refund found with ID '{lookup}'.")
        if current["status"] == STATUS_ISSUED:
            return _result(
                False,
                f"Refund '{lookup}' has already been issued.",
                current,
            )
        if current["status"] == STATUS_REJECTED:
            return _result(
                False,
                f"Refund '{lookup}' was rejected and cannot be issued.",
                current,
            )

        # Re-read the order so a later status or date change cannot slip
        # through after the earlier checks.
        current_order = _fetch_order_row(current["order_id"])
        if current_order is None:
            return _result(
                False,
                f"No order found with ID '{current['order_id']}'.",
                current,
            )

        existing_refund = _fetch_refund_for_order(current["order_id"])
        eligibility = _eligibility_from_order(
            current_order,
            existing_refund,
            ignore_refund_id=lookup,
        )
        if not eligibility["ok"]:
            return eligibility

        current_amount = int(current["amount"])
        order_amount = int(current_order["total_amount"])
        if current_amount != order_amount:
            return _result(
                False,
                (
                    f"Refund '{lookup}' cannot be issued because its amount "
                    f"₹{current_amount} does not match the order total ₹{order_amount}."
                ),
                current,
            )

        if _needs_approval(current_amount) and not _approval_complete(current):
            return _result(
                False,
                (
                    f"Refund '{lookup}' of ₹{current_amount} cannot be issued "
                    "without recorded approval."
                ),
                current,
            )

        today = date.today()
        window_start = (today - timedelta(days=REFUND_WINDOW_DAYS)).isoformat()
        today_iso = today.isoformat()

        order_still_eligible = get_app_database().orders.find_one(
            {
                "order_id": current["order_id"],
                "status": "delivered",
                "delivered_date": {
                    "$gte": window_start,
                    "$lte": today_iso,
                },
                "total_amount": current_amount,
            },
            {"_id": 1},
        )
        if order_still_eligible is None:
            latest = _fetch_refund(lookup)
            latest_order = _fetch_order_row(current["order_id"])
            if latest_order is None:
                return _result(
                    False,
                    f"Refund '{lookup}' was not issued because the order no longer exists.",
                    latest,
                )
            latest_eligibility = _eligibility_from_order(
                latest_order,
                _fetch_refund_for_order(current["order_id"]),
                ignore_refund_id=lookup,
            )
            if not latest_eligibility["ok"]:
                return latest_eligibility
            return _result(
                False,
                f"Refund '{lookup}' was not issued because a safety check failed.",
                latest,
            )

        issue_filter: dict[str, Any] = {
            "refund_id": lookup,
            "status": STATUS_APPROVED,
            "amount": current_amount,
        }
        if _needs_approval(current_amount):
            issue_filter["approved_by"] = {"$type": "string", "$regex": r"\S"}

        updated = get_app_database().refunds.update_one(
            issue_filter,
            {"$set": {"status": STATUS_ISSUED}},
        )
        if updated.matched_count != 1:
            latest = _fetch_refund(lookup)
            latest_order = _fetch_order_row(current["order_id"])
            if latest_order is None:
                return _result(
                    False,
                    f"Refund '{lookup}' was not issued because the order no longer exists.",
                    latest,
                )
            latest_eligibility = _eligibility_from_order(
                latest_order,
                _fetch_refund_for_order(current["order_id"]),
                ignore_refund_id=lookup,
            )
            if not latest_eligibility["ok"]:
                return latest_eligibility
            if latest is not None and _needs_approval(int(latest["amount"])) and not _approval_complete(latest):
                return _result(
                    False,
                    (
                        f"Refund '{lookup}' of ₹{latest['amount']} cannot be issued "
                        "without recorded approval."
                    ),
                    latest,
                )
            return _result(
                False,
                f"Refund '{lookup}' was not issued because a safety check failed.",
                latest,
            )
        issued = _fetch_refund(lookup)
    except (PyMongoError, MongoDatabaseError):
        return _result(False, "Could not issue the refund.")

    return _result(True, f"Refund '{lookup}' has been issued.", issued)
