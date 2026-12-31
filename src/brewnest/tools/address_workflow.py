import logging

from brewnest.tools.order_tools import (
    get_order,
    update_delivery_address,
)

logger = logging.getLogger(__name__)

ALLOWED_ADDRESS_STATUSES = {
    "placed",
    "packed",
}


def is_successful(result: dict) -> bool:
    """Support the existing structured tool response."""

    return result.get(
        "ok",
        result.get("success", False)
    ) is True


def prepare_address_change(
    order_id: str,
    new_address: str,
) -> dict:
    """Validate a proposed delivery address change."""

    if not isinstance(order_id, str) or not order_id.strip():
        return {
            "success": False,
            "message": "A valid order ID is required.",
            "data": {},
        }

    if (
        not isinstance(new_address, str)
        or not new_address.strip()
    ):
        return {
            "success": False,
            "message": "A valid delivery address is required.",
            "data": {},
        }

    order_id = order_id.strip()
    new_address = new_address.strip()

    try:
        result = get_order(order_id)

        if not is_successful(result):
            return {
                "success": False,
                "message": "Unable to retrieve the requested order.",
                "data": {},
            }

        data = result.get("data") or {}

        # Handle nested or flat order data.
        order = data.get("order", data)

        status = str(
            order.get("status", "")
        ).lower()

        if status not in ALLOWED_ADDRESS_STATUSES:
            return {
                "success": False,
                "message": (
                    "Delivery address changes are only allowed "
                    "for placed or packed orders."
                ),
                "data": {},
            }

        return {
            "success": True,
            "message": "Address change requires confirmation.",
            "data": {
                "order_id": order_id,
                "new_address": new_address,
            },
        }

    except Exception as exc:
        logger.error(
            "Address change validation failed: %s",
            type(exc).__name__,
        )

        return {
            "success": False,
            "message": "Unable to validate the address change.",
            "data": {},
        }


def execute_address_change(
    order_id: str,
    new_address: str,
) -> dict:
    """Execute a confirmed delivery address change."""

    try:
        # Existing tool rechecks order status before updating.
        result = update_delivery_address(
            order_id,
            new_address,
        )

        if not is_successful(result):
            return {
                "success": False,
                "message": (
                    "The delivery address could not be updated. "
                    "Please check the current order status."
                ),
                "data": {},
            }

        return {
            "success": True,
            "message": (
                f"Delivery address for order {order_id} "
                "has been updated successfully."
            ),
            "data": {
                "order_id": order_id,
                "new_address": new_address,
            },
        }

    except Exception as exc:
        logger.error(
            "Address update failed: %s",
            type(exc).__name__,
        )

        return {
            "success": False,
            "message": "Unable to confirm the delivery address update.",
            "data": {},
        }