from brewnest.agents.common import (
    create_specialist,
    make_tool,
)

from brewnest.tools.order_tools import (
    find_customer,
    get_orders_for_customer,
    get_order,
)


def create_order_agent():
    """Create the BrewNest Order Agent."""

    tools = [
        make_tool(
            find_customer,
            "Find a customer using their full name, "
            "email address, or phone number. "
            "If multiple customers match, request "
            "their registered email or phone number."
        ),
        make_tool(
            get_orders_for_customer,
            "Retrieve orders belonging to a customer ID "
            "obtained from the find_customer tool."
            "All monetary amounts are in Indian Rupees (INR)."
        ),
        make_tool(
            get_order,
            "Retrieve detailed information about an order "
            "using its order ID. All order totals and item "
            "prices are in Indian Rupees (INR)."
        ),
    ]

    return create_specialist(
        prompt_filename="order_agent.md",
        tools=tools,
    )