import pytest

from unittest.mock import Mock

from brewnest.graph import build_graph, run_chat

from brewnest.agents.supervisor import (
    OUT_OF_SCOPE_REPLY,
    RouteDecision,
)
from brewnest.agents.common import SpecialistResult

from brewnest.tools.handoff_tools import (
    ORDER_AGENT,
    REFUND_AGENT,
    KNOWLEDGE_AGENT,
    MAX_HANDOFFS,
)


# ==================================================
# HELPER FUNCTIONS
# ==================================================

def route_response(next_agent, reply="", in_scope=True):
    """Create a fake Supervisor response."""

    return {
        "structured_response": RouteDecision(
            next_agent=next_agent,
            reason="Test routing decision",
            reply=reply,
            in_scope=in_scope,
        )
    }


def specialist_response(
    answer="",
    handoff_to=None,
    handoff_reason=None,
):
    """Create a fake specialist agent response."""

    return {
        "structured_response": SpecialistResult(
            answer=answer,
            handoff_to=handoff_to,
            handoff_reason=handoff_reason,
        )
    }


# ==================================================
# TEST FIXTURE
# ==================================================

@pytest.fixture
def agents():
    """Create mocked agents without OpenAI API calls."""

    mocked_agents = {
        "supervisor": Mock(),
        ORDER_AGENT: Mock(),
        REFUND_AGENT: Mock(),
        KNOWLEDGE_AGENT: Mock(),
    }

    mocked_agents["supervisor"].invoke.return_value = (
        route_response(ORDER_AGENT)
    )

    for agent_name in [
        ORDER_AGENT,
        REFUND_AGENT,
        KNOWLEDGE_AGENT,
    ]:
        mocked_agents[agent_name].invoke.return_value = (
            specialist_response(
                answer=f"Response from {agent_name}"
            )
        )

    return mocked_agents


# ==================================================
# 1. SUPERVISOR ROUTING
# ==================================================

@pytest.mark.parametrize(
    "target_agent, query",
    [
        (
            ORDER_AGENT,
            "What is the status of order BN1031?"
        ),
        (
            REFUND_AGENT,
            "I want a refund for BN1031."
        ),
        (
            KNOWLEDGE_AGENT,
            "Do you offer free shipping?"
        ),
    ]
)
def test_supervisor_routing(agents, target_agent, query):

    agents["supervisor"].invoke.return_value = (
        route_response(target_agent)
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        query,
        "routing-test",
    )

    assert result["current_agent"] == target_agent

    assert result["route_history"] == [
        "supervisor",
        target_agent,
    ]

    assert result["handoff_count"] == 0

    assert result["human_followup_required"] is False

    assert result["answer"] == (
        f"Response from {target_agent}"
    )

    agents[target_agent].invoke.assert_called_once()

    for agent_name in [
        ORDER_AGENT,
        REFUND_AGENT,
        KNOWLEDGE_AGENT,
    ]:
        if agent_name != target_agent:
            agents[agent_name].invoke.assert_not_called()


# ==================================================
# 2. SUPERVISOR DIRECT RESPONSE
# ==================================================

def test_supervisor_greeting(agents):

    agents["supervisor"].invoke.return_value = (
        route_response(
            "respond",
            reply="Hello! How can I help you?"
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "Hello",
        "greeting-test",
    )

    assert result["answer"] == (
        "Hello! How can I help you?"
    )

    assert result["route_history"] == ["supervisor"]
    assert result["current_agent"] == "supervisor"
    assert result["handoff_count"] == 0

    agents[ORDER_AGENT].invoke.assert_not_called()
    agents[REFUND_AGENT].invoke.assert_not_called()
    agents[KNOWLEDGE_AGENT].invoke.assert_not_called()


def test_supervisor_rejects_out_of_scope(agents):

    agents["supervisor"].invoke.return_value = (
        route_response(
            "out_of_scope",
            reply="```cpp\nint main() { return 0; }\n```",
            in_scope=False,
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "give me the hello code",
        "out-of-scope-test",
    )

    assert result["answer"] == OUT_OF_SCOPE_REPLY
    assert result["route_history"] == ["supervisor"]
    assert result["current_agent"] == "supervisor"
    assert result["handoff_count"] == 0

    agents[ORDER_AGENT].invoke.assert_not_called()
    agents[REFUND_AGENT].invoke.assert_not_called()
    agents[KNOWLEDGE_AGENT].invoke.assert_not_called()


# ==================================================
# 3. ACTUAL AGENT HANDOFF
# ==================================================

def test_order_to_refund_handoff(agents):

    agents["supervisor"].invoke.return_value = (
        route_response(ORDER_AGENT)
    )

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(
            answer="Refund assistance required.",
            handoff_to=REFUND_AGENT,
            handoff_reason="Customer requested refund.",
        )
    )

    agents[REFUND_AGENT].invoke.return_value = (
        specialist_response(
            answer="Your order is eligible for a refund."
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "Check my order and refund eligibility.",
        "handoff-test",
    )

    assert result["route_history"] == [
        "supervisor",
        ORDER_AGENT,
        REFUND_AGENT,
    ]

    assert result["current_agent"] == REFUND_AGENT
    assert result["handoff_count"] == 1

    assert result["answer"] == (
        "Your order is eligible for a refund."
    )

    assert result["human_followup_required"] is False

    agents[ORDER_AGENT].invoke.assert_called_once()
    agents[REFUND_AGENT].invoke.assert_called_once()


# ==================================================
# 4. SELF-HANDOFF PREVENTION
# ==================================================

def test_self_handoff_blocked(agents):

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=ORDER_AGENT,
            handoff_reason="Invalid self-transfer.",
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "Check my order.",
        "self-handoff-test",
    )

    assert result["handoff_count"] == 0

    assert result["route_history"] == [
        "supervisor",
        ORDER_AGENT,
    ]

    assert "clarify" in result["answer"].lower()

    agents[ORDER_AGENT].invoke.assert_called_once()


# ==================================================
# 5. HANDOFF WITHOUT REASON
# ==================================================

def test_handoff_without_reason(agents):

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=REFUND_AGENT,
            handoff_reason=None,
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "I want assistance.",
        "missing-reason-test",
    )

    assert result["handoff_count"] == 0

    assert "clarify" in result["answer"].lower()

    agents[REFUND_AGENT].invoke.assert_not_called()


# ==================================================
# 6. MAXIMUM HANDOFF LIMIT
# ==================================================

def test_maximum_handoff_limit(agents):

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=REFUND_AGENT,
            handoff_reason="Transfer to refund.",
        )
    )

    agents[REFUND_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=KNOWLEDGE_AGENT,
            handoff_reason="Transfer to knowledge.",
        )
    )

    agents[KNOWLEDGE_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=ORDER_AGENT,
            handoff_reason="Transfer to order.",
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "I need assistance.",
        "loop-prevention-test",
    )

    assert result["handoff_count"] == MAX_HANDOFFS

    assert result["human_followup_required"] is True

    assert "human support" in result["answer"].lower()

    assert result["route_history"] == [
        "supervisor",
        ORDER_AGENT,
        REFUND_AGENT,
        KNOWLEDGE_AGENT,
        ORDER_AGENT,
    ]

    assert agents[ORDER_AGENT].invoke.call_count == 2
    assert agents[REFUND_AGENT].invoke.call_count == 1
    assert agents[KNOWLEDGE_AGENT].invoke.call_count == 1


# ==================================================
# 7. SUCCESSFUL RESOLUTION AT HANDOFF LIMIT
# ==================================================

def test_resolution_at_handoff_limit(agents):

    agents[ORDER_AGENT].invoke.side_effect = [
        specialist_response(
            handoff_to=REFUND_AGENT,
            handoff_reason="Refund assistance.",
        ),
        specialist_response(
            answer="Your issue has been resolved."
        ),
    ]

    agents[REFUND_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=KNOWLEDGE_AGENT,
            handoff_reason="Policy assistance.",
        )
    )

    agents[KNOWLEDGE_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=ORDER_AGENT,
            handoff_reason="Order assistance.",
        )
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "Help me with my order.",
        "handoff-boundary-test",
    )

    assert result["handoff_count"] == MAX_HANDOFFS

    assert result["human_followup_required"] is False

    assert result["answer"] == (
        "Your issue has been resolved."
    )


# ==================================================
# 8. CONVERSATION MEMORY
# ==================================================

def test_conversation_memory(agents):

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(
            answer="Order BN1031 has been delivered."
        )
    )

    graph = build_graph(agents=agents)

    thread_id = "memory-test"

    run_chat(
        graph,
        "Check order BN1031.",
        thread_id,
    )

    run_chat(
        graph,
        "When was it delivered?",
        thread_id,
    )

    snapshot = graph.get_state({
        "configurable": {
            "thread_id": thread_id
        }
    })

    messages = snapshot.values["messages"]

    assert len(messages) == 4

    assert messages[0].content == (
        "Check order BN1031."
    )

    assert messages[1].content == (
        "Order BN1031 has been delivered."
    )

    assert messages[2].content == (
        "When was it delivered?"
    )

    # Verify Supervisor actually received history
    supervisor_input = (
        agents["supervisor"].invoke.call_args.args[0]
    )

    assert len(supervisor_input["messages"]) == 3

    assert supervisor_input["messages"][0].content == (
        "Check order BN1031."
    )


# ==================================================
# 9. CONVERSATION ISOLATION
# ==================================================

def test_conversation_isolation(agents):

    graph = build_graph(agents=agents)

    run_chat(
        graph,
        "Check order BN1031.",
        "customer-one",
    )

    run_chat(
        graph,
        "Check order BN1005.",
        "customer-two",
    )

    state_one = graph.get_state({
        "configurable": {
            "thread_id": "customer-one"
        }
    }).values

    state_two = graph.get_state({
        "configurable": {
            "thread_id": "customer-two"
        }
    }).values

    assert len(state_one["messages"]) == 2
    assert len(state_two["messages"]) == 2

    assert state_one["messages"][0].content == (
        "Check order BN1031."
    )

    assert state_two["messages"][0].content == (
        "Check order BN1005."
    )

    assert "BN1005" not in state_one["messages"][0].content

    assert "BN1031" not in state_two["messages"][0].content


# ==================================================
# 10. STATE RESET ON NEW MESSAGE
# ==================================================

def test_state_reset_on_new_message(agents):

    agents["supervisor"].invoke.side_effect = [
        route_response(ORDER_AGENT),
        route_response(KNOWLEDGE_AGENT),
    ]

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(
            handoff_to=REFUND_AGENT,
            handoff_reason="Refund request.",
        )
    )

    graph = build_graph(agents=agents)

    thread_id = "state-reset-test"

    first_result = run_chat(
        graph,
        "I need help with my refund.",
        thread_id,
    )

    assert first_result["handoff_count"] == 1

    second_result = run_chat(
        graph,
        "Do you offer free shipping?",
        thread_id,
    )

    assert second_result["handoff_count"] == 0

    assert second_result["current_agent"] == KNOWLEDGE_AGENT

    assert second_result["route_history"] == [
        "supervisor",
        KNOWLEDGE_AGENT,
    ]

    assert second_result["human_followup_required"] is False

    snapshot = graph.get_state({
        "configurable": {
            "thread_id": thread_id
        }
    })

    assert snapshot.values["handoff_reason"] == ""
    assert len(snapshot.values["messages"]) == 4


# ==================================================
# 11. INVALID CUSTOMER MESSAGE
# ==================================================

@pytest.mark.parametrize(
    "message",
    [None, "", "   "]
)
def test_invalid_customer_message(agents, message):

    graph = build_graph(agents=agents)

    with pytest.raises(
        ValueError,
        match="Customer message is required"
    ):
        run_chat(
            graph,
            message,
            "invalid-message-test",
        )

    agents["supervisor"].invoke.assert_not_called()


# ==================================================
# 12. INVALID THREAD ID
# ==================================================

@pytest.mark.parametrize(
    "thread_id",
    [None, "", "   "]
)
def test_invalid_thread_id(agents, thread_id):

    graph = build_graph(agents=agents)

    with pytest.raises(
        ValueError,
        match="Thread ID is required"
    ):
        run_chat(
            graph,
            "Hello",
            thread_id,
        )

    agents["supervisor"].invoke.assert_not_called()


# ==================================================
# 13. EMPTY FINAL RESPONSE HANDLING
# ==================================================

def test_empty_final_response(agents):

    agents[ORDER_AGENT].invoke.return_value = (
        specialist_response(answer="")
    )

    graph = build_graph(agents=agents)

    result = run_chat(
        graph,
        "Check my order.",
        "empty-response-test",
    )

    assert result["answer"] == (
        "I could not complete your request. "
        "Please provide more details."
    )

    assert result["handoff_count"] == 0