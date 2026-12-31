import argparse

from uuid import uuid4

from brewnest.graph import build_graph, run_chat
from brewnest.checkpoint import get_mongo_checkpointer


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--thread-id",
        default=None,
        help="Existing conversation thread ID",
    )

    args = parser.parse_args()

    thread_id = args.thread_id or str(uuid4())

    with get_mongo_checkpointer() as checkpointer:

        graph = build_graph(
            checkpointer=checkpointer
        )

        print("BrewNest Customer Support")

        print(f"Thread ID: {thread_id}")

        print("Type 'exit' to close the conversation.")

        print("-" * 50)

        while True:

            message = input("\nCustomer: ").strip()

            if message.lower() == "exit":
                print("Conversation ended.")
                break

            if not message:
                continue

            result = run_chat(
                graph=graph,
                message=message,
                thread_id=thread_id,
            )

            print(f"\nBrewNest: {result['answer']}")

            print(
                "Agent Route:",
                " -> ".join(result["route_history"])
            )

            print(
                "Handoff Count:",
                result["handoff_count"]
            )

            if result["approval_required"]:

                print("\nRefund is awaiting admin approval.")

                print(
                    "Refund ID:",
                    result["refund_id"]
                )

                print(
                    "Conversation can resume after admin approval."
                )

                break


if __name__ == "__main__":
    main()