"""Offline checks for the HTML frontend API."""

from __future__ import annotations

import os

from dotenv import load_dotenv
from fastapi.testclient import TestClient

from brewnest.config import PROJECT_ROOT
from mongo_helpers import seed_full_app_fixtures

load_dotenv(PROJECT_ROOT / ".env")

from app.api import app  # noqa: E402


def test_health_check():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["ok"] is True
        assert response.headers.get("cache-control") == "no-store"


def test_customer_and_admin_pages_are_served():
    with TestClient(app) as client:
        chat = client.get("/")
        admin = client.get("/admin")
        css = client.get("/css/style.css")
        chat_js = client.get("/js/chat.js")
        admin_js = client.get("/js/admin.js")

        assert chat.status_code == 200
        assert "BrewNest Customer Support" in chat.text
        assert admin.status_code == 200
        assert "BrewNest Admin Dashboard" in admin.text
        assert css.status_code == 200
        assert chat_js.status_code == 200
        assert admin_js.status_code == 200
        assert "localhost" not in chat_js.text
        assert "127.0.0.1" not in chat_js.text
        assert "/api/chat" in chat_js.text


def test_admin_refunds_require_login():
    with TestClient(app) as client:
        response = client.get("/api/admin/refunds")
        assert response.status_code == 401


def test_admin_login_rejects_invalid_credentials():
    with TestClient(app) as client:
        response = client.post(
            "/api/admin/login",
            json={"username": "wrong-admin", "password": "wrong-password"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid admin credentials."


def test_admin_login_accepts_configured_credentials(mongo_test_db):
    admin_id = os.getenv("BREWNEST_ADMIN_ID", "").strip()
    admin_password = os.getenv("BREWNEST_ADMIN_PASSWORD", "")
    if not admin_id or not admin_password:
        return

    seed_full_app_fixtures(mongo_test_db)

    with TestClient(app) as session_client:
        login = session_client.post(
            "/api/admin/login",
            json={"username": admin_id, "password": admin_password},
        )
        assert login.status_code == 200
        payload = login.json()
        assert payload["authenticated"] is True
        assert payload["csrf_token"]

        session = session_client.get("/api/admin/session")
        assert session.status_code == 200
        assert session.json()["authenticated"] is True

        refunds = session_client.get("/api/admin/refunds")
        assert refunds.status_code == 200
        dashboard = refunds.json()
        assert "metrics" in dashboard
        assert "refunds" in dashboard
        assert dashboard["metrics"]["total"] >= 1
        assert all("_id" not in refund for refund in dashboard["refunds"])

        logout = session_client.post(
            "/api/admin/logout",
            headers={"X-CSRF-Token": payload["csrf_token"]},
            json={},
        )
        assert logout.status_code == 200
        assert session_client.get("/api/admin/refunds").status_code == 401


def test_admin_decision_requires_csrf(mongo_test_db):
    admin_id = os.getenv("BREWNEST_ADMIN_ID", "").strip()
    admin_password = os.getenv("BREWNEST_ADMIN_PASSWORD", "")
    if not admin_id or not admin_password:
        return

    seed_full_app_fixtures(mongo_test_db)

    with TestClient(app) as session_client:
        login = session_client.post(
            "/api/admin/login",
            json={"username": admin_id, "password": admin_password},
        )
        assert login.status_code == 200
        response = session_client.post(
            "/api/admin/refunds/R001/decision",
            json={"thread_id": "missing-thread", "decision": "approved", "reviewed": True},
        )
        assert response.status_code == 403


def test_chat_rejects_empty_message(mongo_test_db):
    seed_full_app_fixtures(mongo_test_db)
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            json={"thread_id": "api-test-thread", "message": "   "},
        )
        assert response.status_code == 400


def test_conversation_is_bound_to_owner_cookie(mongo_test_db):
    seed_full_app_fixtures(mongo_test_db)
    with TestClient(app) as owner_client:
        first = owner_client.get("/api/chat/owner-thread-1")
        assert first.status_code == 200
        assert owner_client.cookies.get("brewnest_chat_owner")

        with TestClient(app) as other_client:
            blocked = other_client.get("/api/chat/owner-thread-1")
            assert blocked.status_code == 404


def test_new_conversation_uses_an_independent_thread(mongo_test_db):
    seed_full_app_fixtures(mongo_test_db)
    with TestClient(app) as client:
        first = client.get("/api/chat/thread-a")
        second = client.get("/api/chat/thread-b")
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()["thread_id"] == "thread-a"
        assert second.json()["thread_id"] == "thread-b"
        assert first.json()["messages"] == []
        assert second.json()["messages"] == []
