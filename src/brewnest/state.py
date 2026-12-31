from langgraph.graph import MessagesState


class BrewNestState(MessagesState):
    """Shared state for the BrewNest multi-agent workflow."""

    # Agent routing
    current_agent: str

    next_agent: str

    final_answer: str

    handoff_count: int

    handoff_reason: str

    human_followup_required: bool

    route_history: list[str]

    # Delivery address modification
    pending_address_change: dict | None

    # Refund awaiting customer confirmation
    pending_refund: dict | None

    # Confirmed refund record or request
    active_refund: dict | None

    # Trusted admin decision
    refund_decision: dict | None