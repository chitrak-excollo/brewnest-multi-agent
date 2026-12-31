import logging
import uuid

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from brewnest.mongo_db import MongoDatabaseError, get_app_database

from brewnest.tools.refund_tools import (
    REFUND_FIELDS,
    calculate_refund,
    request_refund_approval,
    issue_refund,
    APPROVAL_THRESHOLD_RUPEES,
    STATUS_AWAITING_APPROVAL,
    STATUS_APPROVED,
    STATUS_REJECTED,
    STATUS_ISSUED,
    _public_document,
)

logger = logging.getLogger(__name__)


# ==================================================
# 1. STRUCTURED RESPONSE
# ==================================================

def make_result(
    ok: bool,
    message: str,
    data=None,
) -> dict:

    return {
        "ok": ok,
        "message": message,
        "data": data,
    }


# ==================================================
# 2. PREPARE REFUND
# ==================================================

def prepare_refund(
    order_id: str,
    reason: str,
) -> dict:
    """Validate and prepare a refund for confirmation."""

    if not isinstance(order_id, str) or not order_id.strip():
        return make_result(
            False,
            "A valid order ID is required."
        )

    if not isinstance(reason, str) or not reason.strip():
        return make_result(
            False,
            "A valid refund reason is required."
        )

    try:
        calculation = calculate_refund(order_id.strip())

        if not calculation["ok"]:
            return make_result(
                False,
                "The order is not eligible for a refund "
                "or could not be verified."
            )

        data = calculation["data"]

        return make_result(
            True,
            "Refund requires customer confirmation.",
            {
                "request_id": (
                    f"R{uuid.uuid4().hex.upper()}"
                ),
                "order_id": data["order_id"],
                "reason": reason.strip(),
                "amount": data["amount"],
                "needs_approval": data["needs_approval"],
            }
        )

    except Exception as exc:

        logger.error(
            "Refund preparation failed: %s",
            type(exc).__name__,
        )

        return make_result(
            False,
            "Unable to prepare the refund request."
        )


# ==================================================
# 3. CREATE CONFIRMED REFUND
# ==================================================

def create_refund_request(pending: dict) -> dict:
    """Create the refund record after customer confirmation."""

    try:
        result = request_refund_approval(
            order_id=pending["order_id"],
            reason=pending["reason"],
            expected_amount=pending["amount"],
            request_id=pending["request_id"],
        )

        if not result["ok"]:
            return make_result(
                False,
                "Unable to create the refund request. "
                "Please recheck eligibility and refund amount."
            )

        return result

    except Exception as exc:

        logger.error(
            "Refund creation failed: %s",
            type(exc).__name__,
        )

        return make_result(
            False,
            "Unable to confirm refund request creation."
        )


# ==================================================
# 4. GET REFUND DETAILS
# ==================================================

def get_refund(refund_id: str) -> dict:
    """Retrieve the current refund record."""

    if not isinstance(refund_id, str) or not refund_id.strip():
        return make_result(
            False,
            "A valid refund ID is required."
        )

    try:
        document = get_app_database().refunds.find_one(
            {"refund_id": refund_id.strip()},
            REFUND_FIELDS,
        )

        if document is None:
            return make_result(
                False,
                "Refund record was not found."
            )

        return make_result(
            True,
            "Refund retrieved successfully.",
            _public_document(document),
        )

    except (PyMongoError, MongoDatabaseError):

        return make_result(
            False,
            "Unable to retrieve the refund."
        )


# ==================================================
# 5. ADMIN APPROVAL OR REJECTION
# ==================================================

def apply_admin_decision(
    refund_id: str,
    decision: str,
    admin_id: str,
) -> dict:
    """Record a trusted admin decision for a pending refund."""

    if not isinstance(refund_id, str) or not refund_id.strip():
        return make_result(
            False,
            "A valid refund ID is required."
        )

    if not isinstance(admin_id, str) or not admin_id.strip():
        return make_result(
            False,
            "Admin identity is required."
        )

    if (
        not isinstance(decision, str)
        or decision not in ("approved", "rejected")
    ):
        return make_result(
            False,
            "Decision must be approved or rejected."
        )

    refund_id = refund_id.strip()
    admin_id = admin_id.strip()

    try:
        database = get_app_database()
        refund = _public_document(
            database.refunds.find_one({"refund_id": refund_id}, REFUND_FIELDS)
        )

        if refund is None:
            return make_result(
                False,
                "Refund record was not found."
            )

        if refund["amount"] <= APPROVAL_THRESHOLD_RUPEES:
            return make_result(
                False,
                "This refund does not require admin approval."
            )

        # Handle a retry of an already recorded approval.
        if (
            decision == STATUS_APPROVED
            and refund["status"] in (
                STATUS_APPROVED,
                STATUS_ISSUED,
            )
            and refund["approved_by"] == admin_id
        ):
            return make_result(
                True,
                "Approval has already been recorded.",
                refund,
            )

        # Repeated rejection is a no-op.
        if (
            decision == STATUS_REJECTED
            and refund["status"] == STATUS_REJECTED
        ):
            return make_result(
                True,
                "Refund has already been rejected.",
                refund,
            )

        if refund["status"] != STATUS_AWAITING_APPROVAL:
            return make_result(
                False,
                "Refund is not awaiting approval."
            )

        approved_by = (
            admin_id
            if decision == STATUS_APPROVED
            else None
        )

        stored = database.refunds.find_one_and_update(
            {
                "refund_id": refund_id,
                "status": STATUS_AWAITING_APPROVAL,
                "amount": {"$gt": APPROVAL_THRESHOLD_RUPEES},
            },
            {"$set": {"status": decision, "approved_by": approved_by}},
            projection=REFUND_FIELDS,
            return_document=ReturnDocument.AFTER,
        )

        if stored is None:
            return make_result(
                False,
                "Refund status could not be updated."
            )

        return make_result(
            True,
            f"Refund has been {decision}.",
            _public_document(stored),
        )

    except (PyMongoError, MongoDatabaseError) as exc:

        logger.error(
            "Admin refund decision failed: %s",
            type(exc).__name__,
        )

        return make_result(
            False,
            "Unable to record the admin decision."
        )


# ==================================================
# 6. EXECUTE REFUND
# ==================================================

def execute_refund(refund_id: str) -> dict:
    """Execute an eligible and approved mock refund."""

    try:
        result = issue_refund(refund_id)

        if result["ok"]:
            return result

        # If a previous execution already succeeded,
        # recover the existing result without issuing again.
        stored = get_refund(refund_id)

        if (
            stored["ok"]
            and stored["data"]["status"] == STATUS_ISSUED
        ):
            return make_result(
                True,
                "Refund has already been issued.",
                stored["data"],
            )

        return make_result(
            False,
            "Refund could not be issued. "
            "Approval or eligibility may require further review."
        )

    except Exception as exc:

        logger.error(
            "Refund execution failed: %s",
            type(exc).__name__,
        )

        return make_result(
            False,
            "Unable to confirm refund issuance."
        )
