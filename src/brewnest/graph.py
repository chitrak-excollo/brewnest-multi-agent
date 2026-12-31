from collections.abc import Hashable

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import interrupt, Command

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig

from brewnest.state import BrewNestState

from brewnest.agents.supervisor import (
    OUT_OF_SCOPE_REPLY,
    create_supervisor,
)
from brewnest.agents.order_agent import create_order_agent
from brewnest.agents.refund_agent import create_refund_agent
from brewnest.agents.knowledge_agent import create_knowledge_agent

from brewnest.tools.handoff_tools import (
    request_handoff,
    ORDER_AGENT,
    REFUND_AGENT,
    KNOWLEDGE_AGENT,
)

from brewnest.tools.address_workflow import (
    prepare_address_change,
    execute_address_change,
)

from brewnest.tools.refund_workflow import (
    prepare_refund,
    create_refund_request,
    apply_admin_decision,
    execute_refund,
)

from brewnest.tools.refund_tools import (
    STATUS_AWAITING_APPROVAL,
    STATUS_APPROVED,
    STATUS_REJECTED,
    STATUS_ISSUED,
)


# ==================================================
# 1. INITIALIZE CONVERSATION TURN
# ==================================================

def initialize_turn(state: BrewNestState) -> dict:
    """Reset per-turn workflow fields."""

    return {
        "current_agent": "supervisor",
        "next_agent": "supervisor",
        "final_answer": "",
        "handoff_count": 0,
        "handoff_reason": "",
        "human_followup_required": False,
        "route_history": [],

        # Preserve actions awaiting customer confirmation.
        "pending_address_change": state.get(
            "pending_address_change"
        ),

        "pending_refund": state.get("pending_refund"),

        # Reset completed refund workflow fields.
        "active_refund": None,
        "refund_decision": None,
    }


# ==================================================
# 2. INITIAL TURN ROUTING
# ==================================================

def route_turn(state: BrewNestState) -> str:
    """Route pending actions before invoking Supervisor."""

    if state.get("pending_address_change") is not None:
        return "address_confirmation"

    if state.get("pending_refund") is not None:
        return "refund_confirmation"

    return "supervisor"


# ==================================================
# 3. SHARED CONFIRMATION HELPER
# ==================================================

def get_customer_reply(state: BrewNestState) -> str:
    """Retrieve the latest customer reply safely."""

    messages = state.get("messages", [])

    if not messages:
        return ""

    latest = messages[-1]

    if (
        isinstance(latest, HumanMessage)
        and isinstance(latest.content, str)
    ):
        return latest.content.strip().casefold()

    return ""


# ==================================================
# 4. ADDRESS CONFIRMATION NODE
# ==================================================

def address_confirmation_node(
    state: BrewNestState,
) -> dict:
    """Process delivery address confirmation."""

    pending = state.get("pending_address_change")

    updates = {
        "current_agent": ORDER_AGENT,
        "next_agent": "respond",
        "route_history": (
            state["route_history"] + ["address_confirmation"]
        ),
    }

    if not pending:

        updates.update({
            "final_answer": "No address change is pending.",
            "pending_address_change": None,
        })

        return updates

    customer_reply = get_customer_reply(state)

    # Confirm address update.
    if customer_reply == "confirm":

        result = execute_address_change(
            order_id=pending["order_id"],
            new_address=pending["new_address"],
        )

        updates.update({
            "final_answer": result["message"],
            "pending_address_change": None,
        })

        return updates

    # Cancel address update.
    if customer_reply == "cancel":

        updates.update({
            "final_answer": (
                "Your delivery address change has been cancelled. "
                "No changes have been made."
            ),
            "pending_address_change": None,
        })

        return updates

    updates["final_answer"] = (
        "You have a pending delivery address change. "
        "Please type CONFIRM to proceed or CANCEL to discard it."
    )

    return updates


# ==================================================
# 5. REFUND CONFIRMATION NODE
# ==================================================

def refund_confirmation_node(
    state: BrewNestState,
) -> dict:
    """Process explicit customer refund confirmation."""

    pending = state.get("pending_refund")

    updates = {
        "current_agent": REFUND_AGENT,
        "next_agent": "respond",
        "route_history": (
            state["route_history"] + ["refund_confirmation"]
        ),
    }

    if not pending:

        updates.update({
            "pending_refund": None,
            "final_answer": "No refund request is pending.",
        })

        return updates

    customer_reply = get_customer_reply(state)

    # Customer confirms refund creation.
    if customer_reply == "confirm":

        updates.update({
            "pending_refund": None,
            "active_refund": pending,
            "next_agent": "create_refund",
        })

        return updates

    # Customer cancels before refund creation.
    if customer_reply == "cancel":

        updates.update({
            "pending_refund": None,
            "active_refund": None,
            "final_answer": (
                "Your refund request has been cancelled. "
                "No refund has been created."
            ),
        })

        return updates

    # Invalid or unrelated confirmation response.
    updates["final_answer"] = (
        "You have a pending refund request. "
        "Please type CONFIRM to proceed or CANCEL to discard it."
    )

    return updates


# ==================================================
# 6. CREATE REFUND NODE
# ==================================================

def create_refund_node(state: BrewNestState) -> dict:
    """Create the refund record after customer confirmation."""

    pending = state.get("active_refund")

    updates = {
        "current_agent": REFUND_AGENT,
        "route_history": (
            state["route_history"] + ["create_refund"]
        ),
    }

    if not pending:

        updates.update({
            "next_agent": "respond",
            "final_answer": "No valid refund request was found.",
        })

        return updates

    result = create_refund_request(pending)

    if not result["ok"]:

        updates.update({
            "next_agent": "respond",
            "final_answer": result["message"],
        })

        return updates

    refund = result["data"]

    updates["active_refund"] = refund

    status = refund["status"]

    # High-value refund requires a human decision.
    if status == STATUS_AWAITING_APPROVAL:

        answer = (
            f"Your refund request of ₹{refund['amount']} "
            f"for order {refund['order_id']} has been created. "
            "It is waiting for admin approval. "
            "No refund has been issued yet."
        )

        updates.update({
            "next_agent": "refund_approval",
            "final_answer": answer,

            # Save the pending status in conversation history.
            "messages": [
                AIMessage(content=answer)
            ],
        })

        return updates

    # Approved or previously issued request.
    if status in (STATUS_APPROVED, STATUS_ISSUED):

        updates["next_agent"] = "issue_refund"

        return updates

    # Rejected or unexpected refund status.
    updates.update({
        "next_agent": "respond",
        "final_answer": (
            "The refund cannot proceed because of its "
            "current status."
        ),
    })

    return updates


# ==================================================
# 7. HUMAN-IN-THE-LOOP APPROVAL NODE
# ==================================================

def refund_approval_node(state: BrewNestState) -> dict:
    """Pause the graph and wait for a trusted admin decision."""

    refund = state.get("active_refund")

    if not refund:
        raise RuntimeError("Active refund record is missing.")

    # Pause execution here.
    decision = interrupt({
        "type": "refund_approval",
        "refund_id": refund["refund_id"],
        "order_id": refund["order_id"],
        "amount": refund["amount"],
        "reason": refund["reason"],
        "message": "Admin approval is required.",
    })

    # Validate the resume payload.
    if not isinstance(decision, dict):
        raise ValueError("Invalid admin decision.")

    if decision.get("refund_id") != refund["refund_id"]:
        raise ValueError("Refund ID does not match.")

    action = decision.get("decision")
    admin_id = decision.get("admin_id")

    if action not in ("approved", "rejected"):
        raise ValueError("Invalid approval decision.")

    if not isinstance(admin_id, str) or not admin_id.strip():
        raise ValueError("Admin identity is required.")

    return {
        "refund_decision": {
            "decision": action,
            "admin_id": admin_id.strip(),
        },
        "next_agent": "record_admin_decision",
        "route_history": (
            state["route_history"] + ["refund_approval"]
        ),
    }


# ==================================================
# 8. RECORD ADMIN DECISION NODE
# ==================================================

def record_admin_decision_node(
    state: BrewNestState,
) -> dict:
    """Record the admin decision in SQLite."""

    refund = state.get("active_refund")
    decision = state.get("refund_decision")

    updates = {
        "current_agent": REFUND_AGENT,
        "route_history": (
            state["route_history"] + ["record_admin_decision"]
        ),
    }

    if not refund or not decision:

        updates.update({
            "next_agent": "respond",
            "human_followup_required": True,
            "final_answer": (
                "Refund approval information is incomplete."
            ),
        })

        return updates

    result = apply_admin_decision(
        refund_id=refund["refund_id"],
        decision=decision["decision"],
        admin_id=decision["admin_id"],
    )

    if not result["ok"]:

        updates.update({
            "next_agent": "respond",
            "human_followup_required": True,
            "final_answer": result["message"],
        })

        return updates

    stored = result["data"]

    updates["active_refund"] = stored

    # Admin approved.
    if stored["status"] in (
        STATUS_APPROVED,
        STATUS_ISSUED,
    ):

        updates["next_agent"] = "issue_refund"

        return updates

    # Admin rejected.
    if stored["status"] == STATUS_REJECTED:

        updates.update({
            "next_agent": "respond",
            "final_answer": (
                f"Your refund request for order "
                f"{stored['order_id']} has been rejected. "
                "No refund has been issued."
            ),
        })

        return updates

    updates.update({
        "next_agent": "respond",
        "human_followup_required": True,
        "final_answer": (
            "The refund status requires further review."
        ),
    })

    return updates


# ==================================================
# 9. ISSUE REFUND NODE
# ==================================================

def issue_refund_node(state: BrewNestState) -> dict:
    """Issue an approved and eligible mock refund."""

    refund = state.get("active_refund")

    updates = {
        "current_agent": REFUND_AGENT,
        "next_agent": "respond",
        "route_history": (
            state["route_history"] + ["issue_refund"]
        ),
    }

    if not refund:

        updates["final_answer"] = (
            "No confirmed refund record exists."
        )

        return updates

    result = execute_refund(
        refund["refund_id"]
    )

    if not result["ok"]:

        updates.update({
            "final_answer": result["message"],
            "human_followup_required": True,
        })

        return updates

    issued = result["data"]

    updates.update({
        "active_refund": issued,
        "final_answer": (
            f"Your mock refund of ₹{issued['amount']} "
            f"for order {issued['order_id']} "
            "has been recorded as issued. "
            f"Refund reference: {issued['refund_id']}. "
            "No real money has been transferred."
        ),
    })

    return updates


# ==================================================
# 10. BUILD LANGGRAPH WORKFLOW
# ==================================================

def build_graph(checkpointer=None, agents=None):
    """Build and compile the BrewNest multi-agent graph."""

    if agents is None:

        agents = {
            "supervisor": create_supervisor(),
            ORDER_AGENT: create_order_agent(),
            REFUND_AGENT: create_refund_agent(),
            KNOWLEDGE_AGENT: create_knowledge_agent(),
        }

    # --------------------------------------------------
    # Supervisor Node
    # --------------------------------------------------

    def supervisor_node(state: BrewNestState) -> dict:

        result = agents["supervisor"].invoke({
            "messages": state["messages"]
        })

        decision = result["structured_response"]
        out_of_scope = (
            decision.next_agent == "out_of_scope"
            or not getattr(decision, "in_scope", True)
        )

        if out_of_scope:
            return {
                "current_agent": "supervisor",
                "next_agent": "respond",
                "final_answer": OUT_OF_SCOPE_REPLY,
                "route_history": (
                    state["route_history"] + ["supervisor"]
                ),
            }

        return {
            "current_agent": "supervisor",
            "next_agent": decision.next_agent,
            "final_answer": decision.reply,
            "route_history": (
                state["route_history"] + ["supervisor"]
            ),
        }

    # --------------------------------------------------
    # Specialist Node Factory
    # --------------------------------------------------

    def create_specialist_node(agent_name: str):

        def specialist_node(state: BrewNestState) -> dict:

            result = agents[agent_name].invoke({
                "messages": state["messages"]
            })

            response = result.get("structured_response")

            updates = {
                "current_agent": agent_name,
                "route_history": (
                    state["route_history"] + [agent_name]
                ),
            }

            # Validate structured response
            if response is None:

                print(f"[ERROR] Agent: {agent_name}")
                print(f"[ERROR] Result keys: {list(result.keys())}")
                print("[ERROR] Structured response is None")

                updates.update({
                    "next_agent": "respond",
                    "final_answer": (
                        "I could not confirm the result of your "
                        "request. Please check its status before "
                        "submitting it again."
                    ),
                })

                return updates

            # Prevent multiple conflicting actions.
            proposed_actions = sum([
                response.address_change is not None,
                response.refund_request is not None,
                response.handoff_to is not None,
            ])

            if proposed_actions > 1:

                updates.update({
                    "next_agent": "respond",
                    "final_answer": (
                        "Please clarify which operation "
                        "you want to perform first."
                    ),
                })

                return updates

            # ------------------------------------------
            # CASE 1: ADDRESS CHANGE
            # ------------------------------------------

            if response.address_change is not None:

                if agent_name != ORDER_AGENT:

                    updates.update({
                        "next_agent": "respond",
                        "final_answer": (
                            "Unable to process the address change."
                        ),
                    })

                    return updates

                proposal = response.address_change

                preparation = prepare_address_change(
                    order_id=proposal.order_id,
                    new_address=proposal.new_address,
                )

                if not preparation["success"]:

                    updates.update({
                        "next_agent": "respond",
                        "final_answer": preparation["message"],
                    })

                    return updates

                pending = preparation["data"]

                updates.update({
                    "pending_address_change": pending,
                    "next_agent": "respond",
                    "final_answer": (
                        f"Please confirm the delivery address change "
                        f"for order {pending['order_id']}.\n\n"
                        f"New address: {pending['new_address']}\n\n"
                        "Type CONFIRM to proceed or CANCEL to discard."
                    ),
                })

                return updates

            # ------------------------------------------
            # CASE 2: REFUND REQUEST
            # ------------------------------------------

            if response.refund_request is not None:

                if agent_name != REFUND_AGENT:

                    updates.update({
                        "next_agent": "respond",
                        "final_answer": (
                            "Unable to process the refund request."
                        ),
                    })

                    return updates

                proposal = response.refund_request

                preparation = prepare_refund(
                    order_id=proposal.order_id,
                    reason=proposal.reason,
                )

                if not preparation["ok"]:

                    updates.update({
                        "next_agent": "respond",
                        "final_answer": preparation["message"],
                    })

                    return updates

                pending = preparation["data"]

                approval_message = (
                    "Admin approval will be required."
                    if pending["needs_approval"]
                    else "Admin approval is not required."
                )

                updates.update({
                    "pending_refund": pending,
                    "next_agent": "respond",
                    "final_answer": (
                        "Please confirm your refund request.\n\n"
                        f"Order ID: {pending['order_id']}\n"
                        f"Refund amount: ₹{pending['amount']}\n"
                        f"Reason: {pending['reason']}\n"
                        f"{approval_message}\n\n"
                        "Type CONFIRM to proceed or CANCEL to discard."
                    ),
                })

                return updates

            # ------------------------------------------
            # CASE 3: AGENT HANDOFF
            # ------------------------------------------

            if response.handoff_to is not None:

                handoff = request_handoff(
                    current_agent=agent_name,
                    target_agent=response.handoff_to,
                    reason=response.handoff_reason or "",
                    handoff_count=state["handoff_count"],
                )

                if handoff["success"]:

                    data = handoff["data"]

                    updates.update({
                        "next_agent": data["target_agent"],
                        "handoff_count": data["next_handoff_count"],
                        "handoff_reason": data["reason"],
                    })

                    return updates

                needs_human = handoff["data"].get(
                    "human_followup_required",
                    False,
                )

                updates.update({
                    "next_agent": "respond",
                    "human_followup_required": needs_human,
                    "final_answer": (
                        "Your request needs further assistance "
                        "from a human support representative."
                        if needs_human
                        else
                        "I could not complete your request. "
                        "Please clarify what assistance you need."
                    ),
                })

                return updates

            # ------------------------------------------
            # CASE 4: NORMAL AGENT RESPONSE
            # ------------------------------------------

            updates.update({
                "next_agent": "respond",
                "final_answer": response.answer,
            })

            return updates

        return specialist_node

    # --------------------------------------------------
    # Conditional Routing
    # --------------------------------------------------

    def route_next(state: BrewNestState) -> str:

        return state["next_agent"]

    # --------------------------------------------------
    # Final Response Node
    # --------------------------------------------------

    def response_node(state: BrewNestState) -> dict:

        answer = state["final_answer"]

        if not answer.strip():

            answer = (
                "I could not complete your request. "
                "Please provide more details."
            )

        return {
            "final_answer": answer,
            "messages": [
                AIMessage(content=answer)
            ],
        }

    # ==================================================
    # 11. REGISTER GRAPH NODES
    # ==================================================

    workflow = StateGraph(BrewNestState)

    workflow.add_node(
        "initialize_turn",
        initialize_turn
    )

    workflow.add_node(
        "supervisor",
        supervisor_node
    )

    workflow.add_node(
        ORDER_AGENT,
        create_specialist_node(ORDER_AGENT)
    )

    workflow.add_node(
        REFUND_AGENT,
        create_specialist_node(REFUND_AGENT)
    )

    workflow.add_node(
        KNOWLEDGE_AGENT,
        create_specialist_node(KNOWLEDGE_AGENT)
    )

    workflow.add_node(
        "address_confirmation",
        address_confirmation_node
    )

    workflow.add_node(
        "refund_confirmation",
        refund_confirmation_node
    )

    workflow.add_node(
        "create_refund",
        create_refund_node
    )

    workflow.add_node(
        "refund_approval",
        refund_approval_node
    )

    workflow.add_node(
        "record_admin_decision",
        record_admin_decision_node
    )

    workflow.add_node(
        "issue_refund",
        issue_refund_node
    )

    workflow.add_node(
        "respond",
        response_node
    )

    # ==================================================
    # 12. DEFINE GRAPH ROUTES
    # ==================================================

    specialist_routes: dict[Hashable, str] = {
        ORDER_AGENT: ORDER_AGENT,
        REFUND_AGENT: REFUND_AGENT,
        KNOWLEDGE_AGENT: KNOWLEDGE_AGENT,
        "respond": "respond",
    }

    workflow.add_edge(
        START,
        "initialize_turn"
    )

    # Initial routing.
    workflow.add_conditional_edges(
        "initialize_turn",
        route_turn,
        {
            "supervisor": "supervisor",
            "address_confirmation": "address_confirmation",
            "refund_confirmation": "refund_confirmation",
        }
    )

    # Supervisor routing.
    workflow.add_conditional_edges(
        "supervisor",
        route_next,
        specialist_routes
    )

    # Specialist routing and handoffs.
    for agent_name in [
        ORDER_AGENT,
        REFUND_AGENT,
        KNOWLEDGE_AGENT,
    ]:

        workflow.add_conditional_edges(
            agent_name,
            route_next,
            specialist_routes
        )

    # Address confirmation.
    workflow.add_edge(
        "address_confirmation",
        "respond"
    )

    # Refund confirmation.
    workflow.add_conditional_edges(
        "refund_confirmation",
        route_next,
        {
            "create_refund": "create_refund",
            "respond": "respond",
        }
    )

    # Refund creation routing.
    workflow.add_conditional_edges(
        "create_refund",
        route_next,
        {
            "refund_approval": "refund_approval",
            "issue_refund": "issue_refund",
            "respond": "respond",
        }
    )

    # Continue after admin approval interrupt.
    workflow.add_edge(
        "refund_approval",
        "record_admin_decision"
    )

    # Process recorded admin decision.
    workflow.add_conditional_edges(
        "record_admin_decision",
        route_next,
        {
            "issue_refund": "issue_refund",
            "respond": "respond",
        }
    )

    # Refund issuance response.
    workflow.add_edge(
        "issue_refund",
        "respond"
    )

    # End workflow.
    workflow.add_edge(
        "respond",
        END
    )

    # ==================================================
    # 13. COMPILE GRAPH
    # ==================================================

    if checkpointer is None:
        checkpointer = InMemorySaver()

    return workflow.compile(
        checkpointer=checkpointer
    )


# ==================================================
# 14. GRAPH CONFIGURATION HELPER
# ==================================================

def get_graph_config(thread_id: str) -> RunnableConfig:

    if not isinstance(thread_id, str) or not thread_id.strip():
        raise ValueError("Thread ID is required.")

    return {
        "configurable": {
            "thread_id": thread_id.strip()
        },
        "recursion_limit": 50,
    }


# ==================================================
# 15. CHECK PENDING APPROVAL
# ==================================================

def is_waiting_for_approval(snapshot) -> bool:

    return (
        "refund_approval" in snapshot.next
        and any(
            task.interrupts
            for task in snapshot.tasks
        )
    )


# ==================================================
# 16. FORMAT GRAPH RESPONSE
# ==================================================

def format_chat_result(
    result: dict,
    approval_required: bool = False,
) -> dict:

    active_refund = result.get("active_refund") or {}

    return {
        "answer": result.get("final_answer", ""),
        "current_agent": result.get("current_agent"),
        "handoff_count": result.get("handoff_count", 0),
        "route_history": result.get("route_history", []),

        "human_followup_required": result.get(
            "human_followup_required",
            False
        ),

        "confirmation_required": (
            result.get("pending_address_change") is not None
            or result.get("pending_refund") is not None
        ),

        "approval_required": approval_required,

        "refund_id": active_refund.get("refund_id"),
    }


# ==================================================
# 17. CUSTOMER CHAT EXECUTION
# ==================================================

def run_chat(
    graph,
    message: str,
    thread_id: str,
) -> dict:
    """Execute one customer conversation turn."""

    if not isinstance(message, str) or not message.strip():
        raise ValueError("Customer message is required.")

    config = get_graph_config(thread_id)

    snapshot = graph.get_state(config)

    # Customer messages cannot resume admin approval.
    if is_waiting_for_approval(snapshot):

        return format_chat_result(
            snapshot.values,
            approval_required=True,
        )

    # Do not overwrite unfinished workflow execution.
    if snapshot.next:

        raise RuntimeError(
            "The conversation has an unfinished workflow."
        )

    result = graph.invoke(
        {
            "messages": [
                HumanMessage(content=message.strip())
            ]
        },
        config=config,
    )

    return format_chat_result(
        result,
        approval_required=bool(
            result.get("__interrupt__")
        ),
    )


# ==================================================
# 18. RESUME REFUND AFTER ADMIN DECISION
# ==================================================

def resume_refund(
    graph,
    thread_id: str,
    refund_id: str,
    decision: str,
    admin_id: str,
) -> dict:
    """Resume a paused refund using a trusted admin decision."""

    if not isinstance(refund_id, str) or not refund_id.strip():
        raise ValueError("Refund ID is required.")

    if not isinstance(decision, str):
        raise ValueError("Invalid admin decision.")

    decision = decision.strip().casefold()

    if decision not in ("approved", "rejected"):
        raise ValueError(
            "Decision must be approved or rejected."
        )

    if not isinstance(admin_id, str) or not admin_id.strip():
        raise ValueError("Admin identity is required.")

    config = get_graph_config(thread_id)

    snapshot = graph.get_state(config)

    # Verify the thread is actually waiting for approval.
    if not is_waiting_for_approval(snapshot):

        raise ValueError(
            "No refund is awaiting approval in this conversation."
        )

    refund = snapshot.values.get("active_refund") or {}

    # Prevent resuming the wrong refund.
    if refund.get("refund_id") != refund_id.strip():

        raise ValueError(
            "Refund ID does not match the pending refund."
        )

    # Resume the interrupted graph.
    result = graph.invoke(
        Command(
            resume={
                "refund_id": refund_id.strip(),
                "decision": decision,
                "admin_id": admin_id.strip(),
            }
        ),
        config=config,
    )

    return format_chat_result(
        result,
        approval_required=bool(
            result.get("__interrupt__")
        ),
    )