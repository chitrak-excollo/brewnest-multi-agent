from typing import Literal

from pydantic import BaseModel
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

from brewnest.agents.common import (
    get_llm,
    load_prompt,
)


OUT_OF_SCOPE_REPLY = (
    "I can help with BrewNest orders, delivery, refunds, "
    "and store policies. Please ask about one of those topics."
)


class RouteDecision(BaseModel):
    """Structured routing decision."""

    next_agent: Literal[
        "order_agent",
        "refund_agent",
        "knowledge_agent",
        "respond",
        "out_of_scope",
    ]

    reason: str

    reply: str = ""

    in_scope: bool = True


def create_supervisor():
    """Create the Supervisor Agent."""

    return create_agent(
        model=get_llm(),
        tools=[],
        system_prompt=load_prompt("supervisor.md"),
        response_format=ToolStrategy(RouteDecision),
    )