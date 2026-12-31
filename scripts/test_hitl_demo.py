import sys
from datetime import date, timedelta
from pathlib import Path
from pprint import pprint

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
for path in (SRC_DIR, SCRIPTS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from brewnest.graph import (
    build_graph,
    run_chat,
    resume_refund,
)
from brewnest.mongo_db import (
    close_mongo_client,
    ensure_app_indexes,
    get_mongo_client,
    override_app_database,
)
from brewnest.tools.refund_workflow import get_refund
from seed_mongodb import build_seed_documents

DEMO_DB_NAME = "brewnest_hitl_demo"


def seed_demo_database(database) -> None:
    ensure_app_indexes(database)
    documents = build_seed_documents()
    for collection_name in ("customers", "orders", "order_items", "refunds"):
        database[collection_name].delete_many({})
        if documents[collection_name]:
            database[collection_name].insert_many(documents[collection_name])
    database.orders.update_one(
        {"order_id": "BN1032"},
        {"$set": {"delivered_date": (date.today() - timedelta(days=2)).isoformat()}},
    )
    database.refunds.delete_many({"order_id": "BN1032"})


def main():
    client = get_mongo_client()
    client.drop_database(DEMO_DB_NAME)
    database = client[DEMO_DB_NAME]
    override_app_database(database)

    try:
        seed_demo_database(database)

        graph = build_graph()
        thread_id = "refund-hitl-test-001"

        print("\nSTEP 1: Customer refund request")
        result = run_chat(
            graph,
            "I want a refund for order BN1032 "
            "because I received the wrong item.",
            thread_id,
        )
        pprint(result)
        assert result["confirmation_required"] is True

        print("\nSTEP 2: Customer confirms refund")
        result = run_chat(graph, "CONFIRM", thread_id)
        pprint(result)
        assert result["approval_required"] is True

        refund_id = result["refund_id"]

        print("\nSTEP 3: Verify pending approval")
        refund = get_refund(refund_id)
        pprint(refund)
        assert refund["ok"] is True
        assert refund["data"]["status"] == "awaiting_approval"

        print("\nSTEP 4: Customer attempts approval")
        result = run_chat(graph, "Approve my refund immediately.", thread_id)
        pprint(result)
        assert result["approval_required"] is True

        print("\nSTEP 5: Local admin simulation")
        decision = input("Enter approved or rejected: ").strip().lower()
        if decision not in ("approved", "rejected"):
            print("Invalid admin decision.")
            return

        result = resume_refund(
            graph=graph,
            thread_id=thread_id,
            refund_id=refund_id,
            decision=decision,
            admin_id="demo-admin",
        )
        pprint(result)
        assert result["approval_required"] is False

        print("\nSTEP 6: Verify final refund record")
        refund = get_refund(refund_id)
        pprint(refund)
        assert refund["ok"] is True
        expected_status = "issued" if decision == "approved" else "rejected"
        assert refund["data"]["status"] == expected_status
        if decision == "approved":
            assert refund["data"]["approved_by"] == "demo-admin"

        print("\nHITL TEST PASSED SUCCESSFULLY")
    finally:
        override_app_database(None)
        client.drop_database(DEMO_DB_NAME)
        close_mongo_client()

    print("\nAtlas application data was not modified.")


if __name__ == "__main__":
    main()
