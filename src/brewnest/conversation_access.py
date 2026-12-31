"""Bind customer conversations to a browser owner cookie.

Customers do not log in. A conversation thread is therefore treated as a
capability: the first browser that uses a thread ID receives an HttpOnly
owner cookie, and later requests must present that cookie. Guessing another
customer's thread ID is not enough to read or continue that conversation.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import HTTPException, Request, Response
from pymongo.errors import DuplicateKeyError, PyMongoError

from brewnest.mongo_db import MongoDatabaseError, get_app_database

OWNER_COOKIE = "brewnest_chat_owner"
OWNER_COOKIE_MAX_AGE = 60 * 60 * 24 * 30


def _new_owner_id() -> str:
    return secrets.token_urlsafe(24)


def get_owner_id(request: Request) -> str | None:
    owner_id = request.cookies.get(OWNER_COOKIE)
    if isinstance(owner_id, str) and owner_id.strip():
        return owner_id.strip()
    return None


def set_owner_cookie(response: Response, owner_id: str, *, secure: bool) -> None:
    response.set_cookie(
        key=OWNER_COOKIE,
        value=owner_id,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=OWNER_COOKIE_MAX_AGE,
        path="/",
    )


def bind_or_require_thread_owner(thread_id: str, owner_id: str) -> None:
    """Create or verify the owner mapping for one conversation thread."""
    try:
        collection = get_app_database().conversation_owners
        existing = collection.find_one({"thread_id": thread_id}, {"_id": 0, "owner_id": 1})
        if existing is None:
            try:
                collection.insert_one(
                    {
                        "thread_id": thread_id,
                        "owner_id": owner_id,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                return
            except DuplicateKeyError:
                existing = collection.find_one(
                    {"thread_id": thread_id},
                    {"_id": 0, "owner_id": 1},
                )

        if existing is None or existing.get("owner_id") != owner_id:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    except HTTPException:
        raise
    except (PyMongoError, MongoDatabaseError) as exc:
        raise HTTPException(
            status_code=503,
            detail="We could not complete your request. Please refresh the conversation and try again.",
        ) from exc


def ensure_conversation_access(
    request: Request,
    response: Response,
    thread_id: str,
    *,
    secure_cookie: bool,
) -> str:
    """Ensure the caller owns this thread, creating a cookie when needed."""
    owner_id = get_owner_id(request)
    if owner_id is None:
        owner_id = _new_owner_id()
        set_owner_cookie(response, owner_id, secure=secure_cookie)
    bind_or_require_thread_owner(thread_id, owner_id)
    return owner_id
