import os

from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel

from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.tools import StructuredTool

from brewnest.config import PROJECT_ROOT, PROMPTS_DIR


class AddressChangeRequest(BaseModel):
    """Proposed delivery address modification."""

    order_id: str
    new_address: str


class RefundRequest(BaseModel):
    """Proposed refund operation."""

    order_id: str
    reason: str


class SpecialistResult(BaseModel):
    """Structured response from a specialist agent."""

    answer: str

    handoff_to: Literal[
        "order_agent",
        "refund_agent",
        "knowledge_agent"
    ] | None = None

    handoff_reason: str | None = None

    address_change: AddressChangeRequest | None = None

    refund_request: RefundRequest | None = None


def get_llm() -> ChatOpenAI:
    """Initialize the configured chat model."""

    load_dotenv(PROJECT_ROOT / ".env")

    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is missing.")

    return ChatOpenAI(
        model=os.getenv(
            "OPENAI_CHAT_MODEL",
            "gpt-6-luna"
        )
    )


def load_prompt(filename: str) -> str:
    """Load an agent system prompt."""

    prompt_path = PROMPTS_DIR / filename

    if not prompt_path.exists():
        raise FileNotFoundError(
            f"Prompt file not found: {prompt_path}"
        )

    content = prompt_path.read_text(
        encoding="utf-8"
    )

    if not content.strip():
        raise ValueError(
            f"Prompt file is empty: {filename}"
        )

    return content


def make_tool(function, description: str):
    """Convert an existing Python function into a tool."""

    return StructuredTool.from_function(
        func=function,
        description=description
    )


def create_specialist(prompt_filename: str, tools: list):
    """Create a specialist agent."""

    return create_agent(
        model=get_llm(),
        tools=tools,
        system_prompt=load_prompt(prompt_filename),
        response_format=ToolStrategy(SpecialistResult),
    )