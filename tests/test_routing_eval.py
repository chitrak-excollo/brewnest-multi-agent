"""Routing and outcome eval for scenarios 1-17 in ``conversations.yaml``.

Runs the real agents, so it needs OPENAI_API_KEY and makes paid model calls.
Plain ``pytest`` skips it. Run it with::

    pytest -m eval

Each scenario gets a freshly seeded isolated MongoDB database, so Atlas
application data is never modified. Scenario 18 (restart) is a manual test.
"""

from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from dotenv import load_dotenv
from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import trace

from brewnest.config import PROJECT_ROOT
from brewnest.graph import build_graph, resume_refund, run_chat
from brewnest.mongo_db import get_app_database, get_mongo_client, override_app_database
from mongo_helpers import TEST_APP_DB_NAME, seed_full_app_fixtures

pytestmark = pytest.mark.eval

PASS_MARK = 15
AGENTS = {"supervisor", "order_agent", "refund_agent", "knowledge_agent"}

SCENARIOS = [
    scenario
    for scenario in yaml.safe_load(
        Path(__file__).with_name("conversations.yaml").read_text(encoding="utf-8")
    )
    if scenario.get("scored", True)
]


def add_to_path(path: list[str], route_history: list[str]) -> None:
    """Add one turn's agents, using the comparison rule in conversations.yaml."""
    for node in route_history:
        if node not in AGENTS or (node == "supervisor" and path):
            continue
        if not path or path[-1] != node:
            path.append(node)


def read_order(order_id: str) -> dict:
    """Read the database values that ``expected_db`` can check."""
    database = get_app_database()
    order = database.orders.find_one(
        {"order_id": order_id},
        {"_id": 0, "delivery_address": 1},
    )
    refund = database.refunds.find_one(
        {"order_id": order_id},
        {"_id": 0, "status": 1, "amount": 1},
    )
    return {
        "delivery_address": None if order is None else order.get("delivery_address"),
        "refund_status": None if refund is None else refund["status"],
        "refund_amount": None if refund is None else refund["amount"],
    }


def run_scenario(graph, scenario: dict) -> dict:
    """Run one conversation and record its agent path, replies and final data."""
    thread_id = f"eval-{scenario['id']}-{uuid4()}"
    outcome = {"path": [], "replies": [], "db": {}, "error": None}
    result = {}

    try:
        for message in scenario["messages"]:
            # Without a pending action, CONFIRM would be routed as a new request.
            if message == "CONFIRM" and not result.get("confirmation_required"):
                outcome["error"] = "No confirmation was requested"
                break
            result = run_chat(graph, message, thread_id)
            add_to_path(outcome["path"], result["route_history"])
            outcome["replies"].append(result["answer"])

        admin = scenario.get("admin_decision")
        if admin and not outcome["error"]:
            if result["approval_required"]:
                result = resume_refund(
                    graph, thread_id, result["refund_id"], admin["decision"], "eval-admin"
                )
                outcome["replies"].append(result["answer"])
            else:
                outcome["error"] = "Did not pause for admin approval"
    except Exception as exc:  # One broken scenario must not stop the eval.
        outcome["error"] = f"{type(exc).__name__}: {exc}"

    outcome["confirmation_pending"] = bool(result.get("confirmation_required"))
    outcome["db"] = {
        order_id: read_order(order_id) for order_id in scenario.get("expected_db", {})
    }
    return outcome


@pytest.fixture(scope="module")
def outcomes() -> dict[int, dict]:
    """Run every scenario once and share the results between the tests."""
    load_dotenv(PROJECT_ROOT / ".env")
    graph = build_graph()
    results = {}

    for scenario in SCENARIOS:
        with pytest.MonkeyPatch.context():
            client = get_mongo_client()
            client.drop_database(TEST_APP_DB_NAME)
            override_app_database(client[TEST_APP_DB_NAME])
            seed_full_app_fixtures(client[TEST_APP_DB_NAME])

            try:
                with trace(
                    name=f"routing-eval-{scenario['id']}",
                    inputs={"messages": scenario["messages"]},
                    tags=["routing-eval"],
                ) as run:
                    outcome = run_scenario(graph, scenario)
                    run.end(
                        outputs={
                            **outcome,
                            "expected_path": scenario["expected_path"],
                            "routing_passed": outcome["path"] == scenario["expected_path"],
                        }
                    )
                results[scenario["id"]] = outcome
            finally:
                override_app_database(None)
                client.drop_database(TEST_APP_DB_NAME)

    wait_for_all_tracers()
    return results


def test_routing_accuracy(outcomes, capsys, request) -> None:
    lines = [f"{'#':>2}  {'Result':<6}  {'Expected path':<44}  Actual path"]
    score = 0

    for scenario in SCENARIOS:
        outcome = outcomes[scenario["id"]]
        passed = outcome["path"] == scenario["expected_path"]
        score += passed
        lines.append(
            f"{scenario['id']:>2}  {'PASS' if passed else 'FAIL':<6}  "
            f"{' > '.join(scenario['expected_path']):<44}  {' > '.join(outcome['path'])}"
        )

    lines.append(f"\nRouting score: {score}/{len(SCENARIOS)} (pass mark {PASS_MARK})")
    lines.append("\nFinal replies, to check against expected_outcome:")
    for scenario in SCENARIOS:
        outcome = outcomes[scenario["id"]]
        reply = " ".join(outcome["replies"][-1].split()) if outcome["replies"] else "(none)"
        lines.append(f"{scenario['id']:>2}  {reply}")
        if outcome["error"]:
            lines.append(f"    ERROR: {outcome['error']}")

    # The terminal writer copes with ₹ on Windows consoles, unlike print().
    with capsys.disabled():
        writer = request.config.get_terminal_writer()
        writer.line()
        for line in lines:
            writer.line(line)

    assert score >= PASS_MARK


@pytest.mark.parametrize(
    "scenario",
    [scenario for scenario in SCENARIOS if "expected_db" in scenario],
    ids=lambda scenario: f"scenario-{scenario['id']}",
)
def test_outcome(outcomes, scenario) -> None:
    outcome = outcomes[scenario["id"]]
    assert outcome["error"] is None, outcome["replies"]
    # A request that should be refused must not be offered for confirmation.
    assert not outcome["confirmation_pending"], outcome["replies"][-1]

    for order_id, expected in scenario["expected_db"].items():
        for field, value in expected.items():
            actual = outcome["db"][order_id][field]
            if field == "delivery_address":
                # The agent may change punctuation or capitals in an address.
                actual, value = (re.findall(r"\w+", text.lower()) for text in (actual, value))
            assert actual == value, f"{order_id} {field}; replies: {outcome['replies']}"

    note = scenario.get("admin_decision", {}).get("note")
    if note:
        assert note in outcome["replies"][-1], "The admin's reason is missing from the reply"
