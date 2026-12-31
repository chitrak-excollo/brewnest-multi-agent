"""Manual pytest checks for the plain Python refund functions.

Each test runs against an isolated MongoDB database so Atlas seed records
and the legacy ``data/orders.db`` file are never modified.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from brewnest.tools.refund_tools import (
    calculate_refund,
    check_refund_eligibility,
    issue_refund,
    request_refund_approval,
)
from brewnest.tools.refund_workflow import apply_admin_decision
from mongo_helpers import refresh_refund_window_orders, seed_full_app_fixtures

# Seeded orders used by these checks:
# BN1031 delivered 3 days ago, ₹1,047
# BN1032 delivered 2 days ago, ₹4,398
# BN1033 delivered 12 days ago, ₹898
# BN1023 shipped
# BN1005 already refunded (R001)
# BN1009 delivered 7 days ago, ₹698  (exactly on the 7-day boundary)
ORDER_WITHIN_WINDOW = "BN1031"
ORDER_ABOVE_THRESHOLD = "BN1032"
ORDER_OUTSIDE_WINDOW = "BN1033"
ORDER_SHIPPED = "BN1023"
ORDER_ALREADY_REFUNDED = "BN1005"


def _assert_structured(result: dict) -> None:
    assert isinstance(result, dict)
    assert set(result) >= {"ok", "message", "data"}
    assert isinstance(result["ok"], bool)
    assert isinstance(result["message"], str)
    payload = result["data"]
    if isinstance(payload, dict):
        assert "_id" not in payload


@pytest.fixture
def isolated_db(mongo_test_db):
    """Point refund tools at a private MongoDB copy of the mock catalog."""
    seed_full_app_fixtures(mongo_test_db)
    refresh_refund_window_orders(mongo_test_db)
    return mongo_test_db


def test_delivered_order_within_7_days_is_eligible(isolated_db) -> None:
    result = check_refund_eligibility(ORDER_WITHIN_WINDOW)

    _assert_structured(result)
    assert result["ok"] is True
    assert result["data"]["eligible"] is True
    assert result["data"]["order_id"] == ORDER_WITHIN_WINDOW
    assert result["data"]["status"] == "delivered"
    assert result["data"]["days_since_delivery"] <= 7


def test_delivered_order_older_than_7_days_is_rejected(isolated_db) -> None:
    result = check_refund_eligibility(ORDER_OUTSIDE_WINDOW)

    _assert_structured(result)
    assert result["ok"] is False
    assert result["data"]["eligible"] is False
    assert result["data"]["days_since_delivery"] > 7
    assert "7-day" in result["message"]


def test_shipped_order_is_rejected(isolated_db) -> None:
    result = check_refund_eligibility(ORDER_SHIPPED)

    _assert_structured(result)
    assert result["ok"] is False
    assert result["data"]["status"] == "shipped"
    assert "delivered" in result["message"].lower()


def test_already_refunded_order_is_rejected(isolated_db) -> None:
    result = check_refund_eligibility(ORDER_ALREADY_REFUNDED)

    _assert_structured(result)
    assert result["ok"] is False
    assert result["data"]["existing_refund"] is not None
    assert result["data"]["existing_refund"]["status"] == "issued"
    assert "already has an issued refund" in result["message"]


def test_refund_of_2000_or_less_does_not_require_approval(isolated_db) -> None:
    calculation = calculate_refund(ORDER_WITHIN_WINDOW)
    _assert_structured(calculation)
    assert calculation["ok"] is True
    assert calculation["data"]["amount"] <= 2000
    assert calculation["data"]["needs_approval"] is False

    request = request_refund_approval(ORDER_WITHIN_WINDOW, "damaged")
    _assert_structured(request)
    assert request["ok"] is True
    assert request["data"]["needs_approval"] is False
    assert request["data"]["status"] == "approved"
    assert request["data"]["amount"] <= 2000
    assert "₹" in calculation["message"]


def test_exactly_2000_does_not_require_approval(isolated_db) -> None:
    isolated_db.orders.update_one(
        {"order_id": ORDER_WITHIN_WINDOW},
        {"$set": {"total_amount": 2000}},
    )
    calculation = calculate_refund(ORDER_WITHIN_WINDOW)
    assert calculation["ok"] is True
    assert calculation["data"]["amount"] == 2000
    assert calculation["data"]["needs_approval"] is False

    request = request_refund_approval(ORDER_WITHIN_WINDOW, "damaged")
    assert request["ok"] is True
    assert request["data"]["status"] == "approved"
    issued = issue_refund(request["data"]["refund_id"])
    assert issued["ok"] is True
    assert issued["data"]["status"] == "issued"


def test_refund_above_2000_requires_approval(isolated_db) -> None:
    calculation = calculate_refund(ORDER_ABOVE_THRESHOLD)
    _assert_structured(calculation)
    assert calculation["ok"] is True
    assert calculation["data"]["amount"] > 2000
    assert calculation["data"]["needs_approval"] is True

    request = request_refund_approval(ORDER_ABOVE_THRESHOLD, "wrong item")
    _assert_structured(request)
    assert request["ok"] is True
    assert request["data"]["needs_approval"] is True
    assert request["data"]["status"] == "awaiting_approval"
    assert request["data"]["approved_by"] is None


def test_customer_confirmation_is_not_admin_approval(isolated_db) -> None:
    request = request_refund_approval(
        ORDER_ABOVE_THRESHOLD,
        "wrong item",
        expected_amount=4398,
        request_id="RCONFIRMTEST01",
    )
    assert request["ok"] is True
    assert request["data"]["status"] == "awaiting_approval"
    assert request["data"]["approved_by"] is None

    issued = issue_refund(request["data"]["refund_id"])
    assert issued["ok"] is False
    stored = isolated_db.refunds.find_one({"refund_id": request["data"]["refund_id"]})
    assert stored["status"] == "awaiting_approval"


def test_high_value_refund_cannot_be_issued_without_approval(isolated_db) -> None:
    request = request_refund_approval(ORDER_ABOVE_THRESHOLD, "wrong item")
    assert request["ok"] is True
    refund_id = request["data"]["refund_id"]

    result = issue_refund(refund_id)

    _assert_structured(result)
    assert result["ok"] is False
    assert "approval" in result["message"].lower()
    assert result["data"]["status"] == "awaiting_approval"

    status = isolated_db.refunds.find_one({"refund_id": refund_id})["status"]
    assert status == "awaiting_approval"


def test_high_value_refund_with_valid_approval_can_be_issued(isolated_db) -> None:
    request = request_refund_approval(
        ORDER_ABOVE_THRESHOLD,
        "wrong item",
    )

    assert request["ok"] is True

    refund_id = request["data"]["refund_id"]

    approval = apply_admin_decision(
        refund_id=refund_id,
        decision="approved",
        admin_id="admin",
    )

    assert approval["ok"] is True
    assert approval["data"]["status"] == "approved"
    assert approval["data"]["approved_by"] == "admin"

    result = issue_refund(refund_id)

    _assert_structured(result)

    assert result["ok"] is True
    assert result["data"]["status"] == "issued"
    assert result["data"]["approved_by"] == "admin"
    assert result["data"]["amount"] > 2000


def test_admin_rejection_prevents_issue(isolated_db) -> None:
    request = request_refund_approval(ORDER_ABOVE_THRESHOLD, "wrong item")
    refund_id = request["data"]["refund_id"]
    rejection = apply_admin_decision(refund_id, "rejected", "admin")
    assert rejection["ok"] is True
    assert rejection["data"]["status"] == "rejected"

    issued = issue_refund(refund_id)
    assert issued["ok"] is False
    stored = isolated_db.refunds.find_one({"refund_id": refund_id})
    assert stored["status"] == "rejected"


def test_duplicate_refund_request_is_rejected(isolated_db) -> None:
    first = request_refund_approval(ORDER_WITHIN_WINDOW, "damaged")
    assert first["ok"] is True
    second = request_refund_approval(ORDER_WITHIN_WINDOW, "damaged")
    assert second["ok"] is False
    assert isolated_db.refunds.count_documents({"order_id": ORDER_WITHIN_WINDOW}) == 1


def test_duplicate_confirmation_recovers_same_request(isolated_db) -> None:
    first = request_refund_approval(
        ORDER_WITHIN_WINDOW,
        "damaged",
        expected_amount=1047,
        request_id="RDUPCONFIRM01",
    )
    second = request_refund_approval(
        ORDER_WITHIN_WINDOW,
        "damaged",
        expected_amount=1047,
        request_id="RDUPCONFIRM01",
    )
    assert first["ok"] is True
    assert second["ok"] is True
    assert second["data"]["refund_id"] == first["data"]["refund_id"]
    assert isolated_db.refunds.count_documents({"order_id": ORDER_WITHIN_WINDOW}) == 1


def test_concurrent_refund_requests_create_one_record(isolated_db) -> None:
    def _request() -> dict:
        return request_refund_approval(ORDER_WITHIN_WINDOW, "damaged")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _request(), range(2)))

    successes = [result for result in results if result["ok"]]
    assert len(successes) == 1
    assert isolated_db.refunds.count_documents({"order_id": ORDER_WITHIN_WINDOW}) == 1


def test_conflicting_admin_decisions_are_atomic(isolated_db) -> None:
    request = request_refund_approval(ORDER_ABOVE_THRESHOLD, "wrong item")
    refund_id = request["data"]["refund_id"]

    def _decide(decision: str) -> dict:
        return apply_admin_decision(refund_id, decision, "admin")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_decide, ["approved", "rejected"]))

    successes = [result for result in results if result["ok"]]
    assert len(successes) == 1
    stored = isolated_db.refunds.find_one({"refund_id": refund_id})
    assert stored["status"] in {"approved", "rejected"}


def test_invalid_order_id_returns_structured_failure(isolated_db) -> None:
    result = check_refund_eligibility("BN9999")

    _assert_structured(result)
    assert result["ok"] is False
    assert result["data"] is None
    assert "No order found" in result["message"]
