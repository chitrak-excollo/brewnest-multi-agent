from __future__ import annotations

from pymongo.errors import PyMongoError

from brewnest.graph import (
    get_graph_config,
    is_waiting_for_approval,
    resume_refund,
)
from brewnest.mongo_db import MongoDatabaseError, get_app_database
from brewnest.tools.refund_tools import (
    REFUND_FIELDS,
    STATUS_AWAITING_APPROVAL,
    _public_document,
)


# ==================================================
# 1. GET ALL REFUND RECORDS
# ==================================================

def list_refunds() -> list[dict]:
    """Retrieve all refunds from MongoDB."""

    try:
        rows = list(
            get_app_database().refunds.find({}, REFUND_FIELDS).sort(
                [("created_at", -1), ("refund_id", -1)]
            )
        )
    except (PyMongoError, MongoDatabaseError) as exc:
        raise MongoDatabaseError("Could not load refund records.") from exc

    return [_public_document(row) or {} for row in rows]


# ==================================================
# 2. GET SINGLE REFUND RECORD
# ==================================================

def get_refund(refund_id: str) -> dict | None:
    """Retrieve a refund by its ID."""

    try:
        document = get_app_database().refunds.find_one(
            {"refund_id": refund_id},
            REFUND_FIELDS,
        )
    except (PyMongoError, MongoDatabaseError) as exc:
        raise MongoDatabaseError("Could not load the refund record.") from exc

    return _public_document(document)


# ==================================================
# 3. FIND PAUSED REFUND CONVERSATIONS
# ==================================================

def find_pending_threads(
    graph,
    checkpointer,
    pending_refunds: list[dict],
) -> dict[str, list[str]]:
    """Match pending refund IDs with paused threads."""

    pending_by_id = {
        refund["refund_id"]: refund
        for refund in pending_refunds
    }

    matches = {
        refund_id: []
        for refund_id in pending_by_id
    }

    if not pending_by_id:
        return matches

    seen_threads = set()

    # Discover conversation threads from MongoDB.
    for checkpoint in checkpointer.list(None):

        configurable = checkpoint.config.get(
            "configurable", {}
        )

        thread_id = configurable.get("thread_id")

        checkpoint_ns = configurable.get(
            "checkpoint_ns", ""
        )

        # Ignore internal subgraph checkpoints.
        if checkpoint_ns:
            continue

        if not thread_id:
            continue

        # Check each conversation only once.
        if thread_id in seen_threads:
            continue

        seen_threads.add(thread_id)

        # Always retrieve the latest graph state.
        snapshot = graph.get_state(
            get_graph_config(thread_id)
        )

        if not is_waiting_for_approval(snapshot):
            continue

        state = snapshot.values or {}

        active_refund = state.get(
            "active_refund"
        ) or {}

        refund_id = active_refund.get(
            "refund_id"
        )

        stored_refund = pending_by_id.get(
            refund_id
        )

        if not stored_refund:
            continue

        # Verify that both databases refer
        # to the same refund.
        if (
            active_refund.get("order_id")
            != stored_refund["order_id"]
            or active_refund.get("amount")
            != stored_refund["amount"]
            or active_refund.get("reason")
            != stored_refund["reason"]
        ):
            continue

        matches[refund_id].append(thread_id)

    return matches


# ==================================================
# 4. PROCESS ADMIN DECISION
# ==================================================

def submit_admin_decision(
    graph,
    thread_id: str,
    refund_id: str,
    decision: str,
    admin_id: str,
) -> dict:
    """Resume a pending refund workflow safely."""

    refund = get_refund(refund_id)

    if refund is None:
        raise ValueError("Refund record not found.")

    if refund["status"] != STATUS_AWAITING_APPROVAL:
        raise ValueError(
            "This refund is no longer awaiting approval."
        )

    snapshot = graph.get_state(
        get_graph_config(thread_id)
    )

    if not is_waiting_for_approval(snapshot):
        raise ValueError(
            "The conversation is not awaiting approval."
        )

    active_refund = (
        snapshot.values.get("active_refund") or {}
    )

    if (
        active_refund.get("refund_id") != refund_id
        or active_refund.get("order_id") != refund["order_id"]
        or active_refund.get("amount") != refund["amount"]
        or active_refund.get("reason") != refund["reason"]
    ):
        raise ValueError(
            "Refund record does not match conversation."
        )

    # Reuse the existing LangGraph implementation.
    return resume_refund(
        graph=graph,
        thread_id=thread_id,
        refund_id=refund_id,
        decision=decision,
        admin_id=admin_id,
    )
