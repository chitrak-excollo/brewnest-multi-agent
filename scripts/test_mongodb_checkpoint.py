import argparse
import re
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

from brewnest.checkpoint import get_mongo_checkpointer
from brewnest.graph import (
    build_graph,
    run_chat,
    resume_refund,
    get_graph_config,
)
from brewnest.mongo_db import (
    ensure_app_indexes,
    get_mongo_client,
    override_app_database,
)
from brewnest.tools.refund_workflow import get_refund
from seed_mongodb import build_seed_documents

DEMO_DB_PREFIX = "brewnest_checkpoint_demo_"


def demo_db_name(thread_id: str) -> str:
    return f"{DEMO_DB_PREFIX}{thread_id}"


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
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["pause", "resume"])
    parser.add_argument("--thread-id", required=True)
    parser.add_argument("--decision", choices=["approved", "rejected"])
    args = parser.parse_args()

    thread_id = args.thread_id
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", thread_id):
        raise ValueError("Invalid test thread ID.")
    if args.phase == "resume" and not args.decision:
        raise ValueError("Admin decision is required.")

    client = get_mongo_client()
    database_name = demo_db_name(thread_id)
    database = client[database_name]
    override_app_database(database)

    with get_mongo_checkpointer(db_name="brewnest_checkpointing_test") as checkpointer:
        graph = build_graph(checkpointer=checkpointer)
        config = get_graph_config(thread_id)
        snapshot = graph.get_state(config)

        if args.phase == "pause":
            if snapshot.values:
                raise ValueError("Test already exists. Use a new thread ID.")

            client.drop_database(database_name)
            database = client[database_name]
            override_app_database(database)
            seed_demo_database(database)

            result = run_chat(
                graph,
                "I want a refund for order BN1032 "
                "because I received the wrong item.",
                thread_id,
            )
            pprint(result)
            assert result["confirmation_required"] is True

            result = run_chat(graph, "CONFIRM", thread_id)
            pprint(result)
            assert result["approval_required"] is True

            refund = get_refund(result["refund_id"])
            assert refund["ok"] is True
            assert refund["data"]["status"] == "awaiting_approval"

            print("\nGRAPH SUCCESSFULLY PAUSED")
            print("Thread ID:", thread_id)
            print("Refund ID:", result["refund_id"])
            print("Exiting process. Checkpoint is stored in MongoDB.")

        elif args.phase == "resume":
            if database.orders.count_documents({}) == 0:
                raise FileNotFoundError("Persistent test database not found.")

            active_refund = snapshot.values.get("active_refund")
            if not active_refund:
                raise ValueError("No active refund found in MongoDB.")

            refund_id = active_refund["refund_id"]
            print("\nRECOVERED REFUND FROM MONGODB")
            pprint(active_refund)

            result = resume_refund(
                graph=graph,
                thread_id=thread_id,
                refund_id=refund_id,
                decision=args.decision,
                admin_id="demo-admin",
            )
            pprint(result)
            assert result["approval_required"] is False

            refund = get_refund(refund_id)
            pprint(refund)
            assert refund["ok"] is True
            expected_status = "issued" if args.decision == "approved" else "rejected"
            assert refund["data"]["status"] == expected_status
            print("\nPERSISTENT HITL TEST PASSED")
            client.drop_database(database_name)

    override_app_database(None)


if __name__ == "__main__":
    main()
