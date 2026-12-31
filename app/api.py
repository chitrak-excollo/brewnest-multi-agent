"""HTTP API for the BrewNest HTML customer and admin pages."""

from __future__ import annotations

import hmac
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

from brewnest.admin_service import (
    find_pending_threads,
    list_refunds,
    submit_admin_decision,
)
from brewnest.checkpoint import get_mongo_checkpointer
from brewnest.config import PROJECT_ROOT
from brewnest.conversation_access import ensure_conversation_access
from brewnest.graph import (
    build_graph,
    get_graph_config,
    is_waiting_for_approval,
    run_chat,
)
from brewnest.knowledge_index import ensure_policy_index
from brewnest.mongo_db import (
    MongoDatabaseError,
    close_mongo_client,
    ensure_app_indexes,
    get_mongo_client,
    ping_app_database,
)

load_dotenv(PROJECT_ROOT / ".env")

logger = logging.getLogger(__name__)

FRONTEND_DIR = PROJECT_ROOT / "frontend"
ADMIN_ID = os.getenv("BREWNEST_ADMIN_ID", "").strip()
ADMIN_PASSWORD = os.getenv("BREWNEST_ADMIN_PASSWORD", "")
BREWNEST_ENV = os.getenv("BREWNEST_ENV", "development").strip().lower()
IS_PRODUCTION = BREWNEST_ENV == "production"
COOKIE_SECURE = os.getenv("BREWNEST_COOKIE_SECURE", "").strip().lower() in {
    "1",
    "true",
    "yes",
} or IS_PRODUCTION
SESSION_MAX_AGE = int(os.getenv("BREWNEST_SESSION_MAX_AGE", "28800"))
CHAT_RATE_LIMIT = int(os.getenv("BREWNEST_CHAT_RATE_LIMIT", "30"))
CHAT_RATE_WINDOW_SECONDS = 60

_configured_secret = os.getenv("BREWNEST_SESSION_SECRET", "").strip()
if _configured_secret:
    SESSION_SECRET = _configured_secret
elif IS_PRODUCTION:
    raise RuntimeError("BREWNEST_SESSION_SECRET is required in production.")
else:
    SESSION_SECRET = secrets.token_hex(32)
    logger.warning(
        "BREWNEST_SESSION_SECRET is not set; using a temporary development secret."
    )

CUSTOMER_ERROR = (
    "We could not complete your request. "
    "Please refresh the conversation and try again."
)
ADMIN_ERROR = (
    "The dashboard could not complete the operation. "
    "Refresh and verify the refund status before attempting another decision."
)

_chat_hits: dict[str, deque[float]] = defaultdict(deque)


def _frontend_origins() -> list[str]:
    raw = os.getenv("FRONTEND_ORIGINS", "").strip()
    if raw:
        return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]


def _testing() -> bool:
    return os.getenv("BREWNEST_TESTING", "").strip() == "1"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not _testing():
        try:
            get_mongo_client()
            ensure_app_indexes()
            ping_app_database()
        except MongoDatabaseError:
            logger.exception("MongoDB startup check failed")
            raise
        try:
            ensure_policy_index()
        except Exception:
            logger.exception("ChromaDB initialization failed")
            raise
    yield
    if not _testing():
        close_mongo_client()


app = FastAPI(title="BrewNest Support Desk", lifespan=lifespan)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method in {
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        }:
            origin = request.headers.get("origin")
            if origin and origin.rstrip("/") not in _frontend_origins():
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Request origin is not allowed."},
                )
        response = await call_next(request)
        if request.url.path.startswith("/api/") or request.url.path == "/health":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_frontend_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="brewnest_admin",
    same_site="lax",
    https_only=COOKIE_SECURE,
    max_age=SESSION_MAX_AGE,
)
app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")


class ChatRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class DecisionRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=128)
    decision: str
    reviewed: bool = False


def _secure_equals(left: str, right: str) -> bool:
    left_bytes = left.encode()
    right_bytes = right.encode()
    if len(left_bytes) != len(right_bytes):
        return False
    return hmac.compare_digest(left_bytes, right_bytes)


def _admin_configured() -> bool:
    return bool(ADMIN_ID and ADMIN_PASSWORD)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _enforce_chat_rate_limit(request: Request) -> None:
    if _testing():
        return
    now = time.time()
    bucket = _chat_hits[_client_ip(request)]
    while bucket and now - bucket[0] > CHAT_RATE_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= CHAT_RATE_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait and try again.",
        )
    bucket.append(now)


def _ensure_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def require_admin(request: Request) -> None:
    if not _admin_configured():
        raise HTTPException(
            status_code=503,
            detail="Admin login configuration is missing.",
        )
    if not request.session.get("admin_authenticated"):
        raise HTTPException(status_code=401, detail="Admin login required.")
    if request.session.get("admin_id") != ADMIN_ID:
        raise HTTPException(status_code=401, detail="Admin login required.")


def require_csrf(request: Request) -> None:
    expected = request.session.get("csrf_token")
    provided = request.headers.get("x-csrf-token", "")
    if (
        not isinstance(expected, str)
        or not expected
        or not provided
        or not _secure_equals(expected, provided)
    ):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid.")


def serialize_messages(messages: list) -> list[dict]:
    serialized = []
    for message in messages:
        if isinstance(message, HumanMessage):
            role = "user"
        elif isinstance(message, AIMessage):
            role = "assistant"
        else:
            continue
        if isinstance(message.content, str):
            serialized.append({"role": role, "content": message.content})
    return serialized


def conversation_payload(graph, thread_id: str) -> dict:
    snapshot = graph.get_state(get_graph_config(thread_id))
    state = snapshot.values or {}
    pending_address = state.get("pending_address_change")
    pending_refund = state.get("pending_refund")
    active_refund = state.get("active_refund") or {}
    approval_required = is_waiting_for_approval(snapshot)
    unfinished_workflow = bool(snapshot.next) and not approval_required
    confirmation_required = (
        pending_address is not None or pending_refund is not None
    )
    refund_summary = None
    if approval_required:
        refund_summary = {
            "refund_id": active_refund.get("refund_id"),
            "order_id": active_refund.get("order_id"),
            "amount": active_refund.get("amount"),
        }
    return {
        "thread_id": thread_id,
        "messages": serialize_messages(state.get("messages", [])),
        "approval_required": approval_required,
        "confirmation_required": confirmation_required,
        "unfinished_workflow": unfinished_workflow,
        "chat_disabled": (
            approval_required or confirmation_required or unfinished_workflow
        ),
        "active_refund": refund_summary,
    }


def _refund_groups(refunds: list[dict]) -> dict:
    def by_status(status: str) -> list[dict]:
        return [refund for refund in refunds if refund["status"] == status]

    pending = by_status("awaiting_approval")
    approved = by_status("approved")
    issued = by_status("issued")
    rejected = by_status("rejected")
    return {
        "total": len(refunds),
        "awaiting_approval": len(pending),
        "approved": len(approved),
        "issued": len(issued),
        "rejected": len(rejected),
        "pending_amount": sum(refund["amount"] for refund in pending),
        "issued_amount": sum(refund["amount"] for refund in issued),
        "pending": pending,
    }


@app.exception_handler(Exception)
async def unhandled_error(_request: Request, _exc: Exception) -> JSONResponse:
    logger.exception("Unhandled BrewNest API error")
    return JSONResponse(status_code=500, content={"detail": CUSTOMER_ERROR})


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "brewnest"}


@app.get("/")
def chat_page() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/admin")
def admin_page() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "admin.html")


@app.get("/api/chat/{thread_id}")
def get_conversation(thread_id: str, request: Request, response: Response) -> dict:
    _enforce_chat_rate_limit(request)
    thread_id = thread_id.strip()
    if not thread_id:
        raise HTTPException(status_code=400, detail="Thread ID is required.")
    ensure_conversation_access(
        request,
        response,
        thread_id,
        secure_cookie=COOKIE_SECURE,
    )
    try:
        with get_mongo_checkpointer() as checkpointer:
            graph = build_graph(checkpointer=checkpointer)
            return conversation_payload(graph, thread_id)
    except HTTPException:
        raise
    except Exception:
        logger.exception("BrewNest customer interface error")
        raise HTTPException(status_code=500, detail=CUSTOMER_ERROR)


@app.post("/api/chat")
def post_chat(payload: ChatRequest, request: Request, response: Response) -> dict:
    _enforce_chat_rate_limit(request)
    thread_id = payload.thread_id.strip()
    message = payload.message.strip()
    if not thread_id:
        raise HTTPException(status_code=400, detail="Thread ID is required.")
    if not message:
        raise HTTPException(status_code=400, detail="Customer message is required.")
    ensure_conversation_access(
        request,
        response,
        thread_id,
        secure_cookie=COOKIE_SECURE,
    )

    try:
        with get_mongo_checkpointer() as checkpointer:
            graph = build_graph(checkpointer=checkpointer)
            current = conversation_payload(graph, thread_id)

            if current["approval_required"]:
                raise HTTPException(
                    status_code=409,
                    detail="Your refund request is awaiting admin approval.",
                )
            if current["unfinished_workflow"]:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This conversation has an unfinished operation. "
                        "Please contact support before submitting another request."
                    ),
                )
            if current["confirmation_required"] and message.casefold() not in {
                "confirm",
                "cancel",
            }:
                raise HTTPException(
                    status_code=409,
                    detail="Please confirm or cancel your pending request.",
                )

            run_chat(graph=graph, message=message, thread_id=thread_id)
            return conversation_payload(graph, thread_id)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        logger.exception("BrewNest customer interface error")
        raise HTTPException(status_code=500, detail=CUSTOMER_ERROR)


@app.get("/api/admin/session")
def admin_session(request: Request) -> dict:
    if not _admin_configured():
        raise HTTPException(
            status_code=503,
            detail="Admin login configuration is missing.",
        )
    authenticated = bool(request.session.get("admin_authenticated"))
    payload = {
        "authenticated": authenticated,
        "admin_id": ADMIN_ID if authenticated else None,
    }
    if authenticated:
        payload["csrf_token"] = _ensure_csrf_token(request)
    return payload


@app.post("/api/admin/login")
def admin_login(payload: LoginRequest, request: Request) -> dict:
    if not _admin_configured():
        raise HTTPException(
            status_code=503,
            detail="Admin login configuration is missing.",
        )

    valid_username = _secure_equals(payload.username.strip(), ADMIN_ID)
    valid_password = _secure_equals(payload.password, ADMIN_PASSWORD)
    if not (valid_username and valid_password):
        raise HTTPException(status_code=401, detail="Invalid admin credentials.")

    request.session.clear()
    request.session["admin_authenticated"] = True
    request.session["admin_id"] = ADMIN_ID
    csrf_token = secrets.token_urlsafe(32)
    request.session["csrf_token"] = csrf_token
    return {
        "authenticated": True,
        "admin_id": ADMIN_ID,
        "csrf_token": csrf_token,
    }


@app.post("/api/admin/logout")
def admin_logout(request: Request) -> dict:
    if request.session.get("admin_authenticated"):
        require_csrf(request)
    request.session.clear()
    return {"authenticated": False}


@app.get("/api/admin/refunds")
def admin_refunds(request: Request) -> dict:
    require_admin(request)
    try:
        refunds = list_refunds()
        grouped = _refund_groups(refunds)
        pending = []

        if grouped["pending"]:
            with get_mongo_checkpointer() as checkpointer:
                graph = build_graph(checkpointer=checkpointer)
                thread_matches = find_pending_threads(
                    graph=graph,
                    checkpointer=checkpointer,
                    pending_refunds=grouped["pending"],
                )
            for refund in grouped["pending"]:
                matching_threads = thread_matches.get(refund["refund_id"], [])
                can_decide = len(matching_threads) == 1
                pending.append(
                    {
                        **refund,
                        "thread_id": matching_threads[0] if can_decide else None,
                        "can_decide": can_decide,
                    }
                )
        else:
            pending = []

        return {
            "admin_id": ADMIN_ID,
            "metrics": {
                "total": grouped["total"],
                "awaiting_approval": grouped["awaiting_approval"],
                "approved": grouped["approved"],
                "issued": grouped["issued"],
                "rejected": grouped["rejected"],
                "pending_amount": grouped["pending_amount"],
                "issued_amount": grouped["issued_amount"],
            },
            "pending": pending,
            "refunds": refunds,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("BrewNest admin dashboard error")
        raise HTTPException(status_code=500, detail=ADMIN_ERROR)


@app.post("/api/admin/refunds/{refund_id}/decision")
def admin_decision(
    refund_id: str,
    payload: DecisionRequest,
    request: Request,
) -> dict:
    require_admin(request)
    require_csrf(request)

    if not payload.reviewed:
        raise HTTPException(
            status_code=400,
            detail="Review the refund request before deciding.",
        )

    decision = payload.decision.strip().casefold()
    if decision not in ("approved", "rejected"):
        raise HTTPException(
            status_code=400,
            detail="Decision must be approved or rejected.",
        )

    try:
        refunds = list_refunds()
        pending = [
            refund
            for refund in refunds
            if refund["status"] == "awaiting_approval"
            and refund["refund_id"] == refund_id
        ]
        if len(pending) != 1:
            raise HTTPException(
                status_code=400,
                detail="This refund is no longer awaiting approval.",
            )

        with get_mongo_checkpointer() as checkpointer:
            graph = build_graph(checkpointer=checkpointer)
            thread_matches = find_pending_threads(
                graph=graph,
                checkpointer=checkpointer,
                pending_refunds=pending,
            )
            matching_threads = thread_matches.get(refund_id, [])
            if len(matching_threads) != 1:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Could not identify one unique paused conversation. "
                        "Manual investigation is required."
                    ),
                )
            if matching_threads[0] != payload.thread_id.strip():
                raise HTTPException(
                    status_code=409,
                    detail="Refund record does not match conversation.",
                )

            result = submit_admin_decision(
                graph=graph,
                thread_id=matching_threads[0],
                refund_id=refund_id,
                decision=decision,
                admin_id=ADMIN_ID,
            )

        return {
            "answer": result.get("answer") or "Refund workflow returned.",
            "refund_id": refund_id,
            "decision": decision,
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("BrewNest admin dashboard error")
        raise HTTPException(status_code=500, detail=ADMIN_ERROR)
