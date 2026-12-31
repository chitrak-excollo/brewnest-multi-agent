from brewnest.agents.common import (
    create_specialist,
    make_tool,
)

from brewnest.tools.knowledge_tools import search_policy


def create_knowledge_agent():
    """Create the BrewNest Knowledge Agent."""

    tools = [
        make_tool(
            search_policy,
            "Search the BrewNest policy knowledge base "
            "for shipping, refund, payment, subscription, "
            "product, and customer support information."
        ),
    ]

    return create_specialist(
        prompt_filename="knowledge_agent.md",
        tools=tools,
    )