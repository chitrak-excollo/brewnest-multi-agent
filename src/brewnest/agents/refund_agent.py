from brewnest.agents.common import (
    create_specialist,
    make_tool,
)

from brewnest.tools.refund_tools import (
    check_refund_eligibility,
    calculate_refund,
)


def create_refund_agent():
    """Create the BrewNest Refund Agent."""

    tools = [
        make_tool(
            check_refund_eligibility,
            "Check whether a specific order is eligible "
            "for a refund."
        ),
        make_tool(
            calculate_refund,
            "Calculate the refundable amount for an order "
            "and determine whether human approval is required."
        ),
    ]

    return create_specialist(
        prompt_filename="refund_agent.md",
        tools=tools,
    )