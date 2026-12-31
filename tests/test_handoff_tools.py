import pytest

from brewnest.tools.handoff_tools import (
    ORDER_AGENT,
    REFUND_AGENT,
    KNOWLEDGE_AGENT,
    MAX_HANDOFFS,
    request_handoff,
    handoff_to_order,
    handoff_to_refund,
    handoff_to_knowledge,
)


# --------------------------------------------------
# 1. Successful handoffs between agents
# --------------------------------------------------

@pytest.mark.parametrize(
    "handoff_function, current_agent, target_agent",
    [
        (handoff_to_refund, ORDER_AGENT, REFUND_AGENT),
        (handoff_to_knowledge, ORDER_AGENT, KNOWLEDGE_AGENT),
        (handoff_to_order, REFUND_AGENT, ORDER_AGENT),
        (handoff_to_knowledge, REFUND_AGENT, KNOWLEDGE_AGENT),
        (handoff_to_order, KNOWLEDGE_AGENT, ORDER_AGENT),
        (handoff_to_refund, KNOWLEDGE_AGENT, REFUND_AGENT),
    ]
)
def test_successful_handoff(
    handoff_function,
    current_agent,
    target_agent,
):
    result = handoff_function(
        current_agent=current_agent,
        reason="Customer requires specialist assistance",
        handoff_count=0,
    )

    assert result["success"] is True

    assert result["message"] == (
        "Handoff request created successfully."
    )

    assert result["data"]["source_agent"] == current_agent
    assert result["data"]["target_agent"] == target_agent

    assert result["data"]["reason"] == (
        "Customer requires specialist assistance"
    )

    assert result["data"]["next_handoff_count"] == 1
    assert result["data"]["human_followup_required"] is False


# --------------------------------------------------
# 2. Prevent self-handoff
# --------------------------------------------------

@pytest.mark.parametrize(
    "agent",
    [ORDER_AGENT, REFUND_AGENT, KNOWLEDGE_AGENT]
)
def test_self_handoff(agent):
    result = request_handoff(
        current_agent=agent,
        target_agent=agent,
        reason="Checking self-handoff",
        handoff_count=0,
    )

    assert result["success"] is False
    assert result["data"] == {}

    assert result["message"] == (
        "An agent cannot hand off to itself."
    )


# --------------------------------------------------
# 3. Invalid current agent
# --------------------------------------------------

@pytest.mark.parametrize(
    "current_agent",
    [None, "", "invalid_agent", 123, []]
)
def test_invalid_current_agent(current_agent):
    result = request_handoff(
        current_agent=current_agent,
        target_agent=REFUND_AGENT,
        reason="Customer requested refund",
        handoff_count=0,
    )

    assert result["success"] is False
    assert result["data"] == {}
    assert result["message"] == "Invalid current agent."


# --------------------------------------------------
# 4. Invalid target agent
# --------------------------------------------------

@pytest.mark.parametrize(
    "target_agent",
    [None, "", "invalid_agent", 123, []]
)
def test_invalid_target_agent(target_agent):
    result = request_handoff(
        current_agent=ORDER_AGENT,
        target_agent=target_agent,
        reason="Customer requires assistance",
        handoff_count=0,
    )

    assert result["success"] is False
    assert result["data"] == {}
    assert result["message"] == "Invalid target agent."


# --------------------------------------------------
# 5. Invalid handoff reason
# --------------------------------------------------

@pytest.mark.parametrize(
    "reason",
    [None, "", "   ", 123]
)
def test_invalid_handoff_reason(reason):
    result = handoff_to_refund(
        current_agent=ORDER_AGENT,
        reason=reason,
        handoff_count=0,
    )

    assert result["success"] is False
    assert result["data"] == {}

    assert result["message"] == (
        "A valid handoff reason is required."
    )


# --------------------------------------------------
# 6. Invalid handoff count
# --------------------------------------------------

@pytest.mark.parametrize(
    "handoff_count",
    [-1, True, 2.5, "1", None]
)
def test_invalid_handoff_count(handoff_count):
    result = handoff_to_refund(
        current_agent=ORDER_AGENT,
        reason="Customer requested refund",
        handoff_count=handoff_count,
    )

    assert result["success"] is False
    assert result["data"] == {}
    assert result["message"] == "Invalid handoff count."


# --------------------------------------------------
# 7. Handoff count increment and boundary validation
# --------------------------------------------------

def test_handoff_count_increment():
    result = handoff_to_refund(
        current_agent=ORDER_AGENT,
        reason="   Customer requested refund   ",
        handoff_count=MAX_HANDOFFS - 1,
    )

    assert result["success"] is True

    assert result["data"]["next_handoff_count"] == MAX_HANDOFFS

    assert result["data"]["reason"] == (
        "Customer requested refund"
    )

    assert result["data"]["human_followup_required"] is False


# --------------------------------------------------
# 8. Maximum handoff limit
# --------------------------------------------------

@pytest.mark.parametrize(
    "handoff_count",
    [MAX_HANDOFFS, MAX_HANDOFFS + 1, 100]
)
def test_maximum_handoff_limit(handoff_count):
    result = handoff_to_refund(
        current_agent=ORDER_AGENT,
        reason="Customer requested refund",
        handoff_count=handoff_count,
    )

    assert result["success"] is False

    assert result["message"] == (
        "Maximum handoff limit reached."
    )

    assert result["data"]["human_followup_required"] is True
    assert result["data"]["handoff_count"] == handoff_count