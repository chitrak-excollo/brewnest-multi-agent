ORDER_AGENT = "order_agent"
REFUND_AGENT = "refund_agent"
KNOWLEDGE_AGENT = "knowledge_agent"

VALID_AGENTS = {
    ORDER_AGENT,
    REFUND_AGENT,
    KNOWLEDGE_AGENT,
}

MAX_HANDOFFS = 3

def request_handoff(
    current_agent: str,
    target_agent: str,
    reason: str,
    handoff_count: int,
) -> dict:
    """Validate and create an agent handoff request."""

    # Validate current agent
    if (
        not isinstance(current_agent, str)
        or current_agent not in VALID_AGENTS
    ):
        return {
            "success": False,
            "message": "Invalid current agent.",
            "data": {},
        }

    # Validate target agent
    if (
        not isinstance(target_agent, str)
        or target_agent not in VALID_AGENTS
    ):
        return {
            "success": False,
            "message": "Invalid target agent.",
            "data": {},
        }

    # Prevent self-handoff
    if current_agent == target_agent:
        return {
            "success": False,
            "message": "An agent cannot hand off to itself.",
            "data": {},
        }

    # Validate reason
    if not isinstance(reason, str) or not reason.strip():
        return {
            "success": False,
            "message": "A valid handoff reason is required.",
            "data": {},
        }

    # Validate handoff count
    if type(handoff_count) is not int or handoff_count < 0:
        return {
            "success": False,
            "message": "Invalid handoff count.",
            "data": {},
        }

    # Prevent excessive agent switching
    if handoff_count >= MAX_HANDOFFS:
        return {
            "success": False,
            "message": "Maximum handoff limit reached.",
            "data": {
                "human_followup_required": True,
                "handoff_count": handoff_count,
            },
        }

    # Create handoff request
    return {
        "success": True,
        "message": "Handoff request created successfully.",
        "data": {
            "source_agent": current_agent,
            "target_agent": target_agent,
            "reason": reason.strip(),
            "next_handoff_count": handoff_count + 1,
            "human_followup_required": False,
        },
    }


def handoff_to_order(
    current_agent: str,
    reason: str,
    handoff_count: int,
) -> dict:
    """Request a transfer to the Order Agent."""

    return request_handoff(
        current_agent=current_agent,
        target_agent=ORDER_AGENT,
        reason=reason,
        handoff_count=handoff_count,
    )


def handoff_to_refund(
    current_agent: str,
    reason: str,
    handoff_count: int,
) -> dict:
    """Request a transfer to the Refund Agent."""

    return request_handoff(
        current_agent=current_agent,
        target_agent=REFUND_AGENT,
        reason=reason,
        handoff_count=handoff_count,
    )


def handoff_to_knowledge(
    current_agent: str,
    reason: str,
    handoff_count: int,
) -> dict:
    """Request a transfer to the Knowledge Agent."""

    return request_handoff(
        current_agent=current_agent,
        target_agent=KNOWLEDGE_AGENT,
        reason=reason,
        handoff_count=handoff_count,
    )