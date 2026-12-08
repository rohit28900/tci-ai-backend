import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models import User
from app.schemas.auth import LoginRequest
from app.services import admin, auth
from app.services.departments import AdminRequired


def test_signup_validates_password_and_rejects_role_fields(monkeypatch):
    request_signup = AsyncMock()
    monkeypatch.setattr(auth, "request_signup", request_signup)
    app = create_app(Settings(app_env="test", database_url="postgresql+psycopg://tci:test@localhost/tci"))
    payload = {"email": "employee@example.com", "password": "one long password"}

    with TestClient(app) as client:
        path = "/api/v1/auth/signup"
        assert client.post(path, json={**payload, "password": "short"}).status_code == 422
        assert client.post(path, json={**payload, "is_admin": True}).status_code == 422
        response = client.post(path, json=payload)
        assert response.status_code == 202
        assert response.content == b""
        assert client.get("/api/v1/admin/signup-requests").status_code == 401

    request_signup.assert_awaited_once()


def test_pending_signup_blocks_sessions_until_approved(monkeypatch):
    user = User(id=uuid4(), email="employee@example.com", password_hash="encoded",
                is_active=False, is_admin=False, signup_pending=True, department_id=None)
    repository = MagicMock()
    repository.find_by_email = AsyncMock(return_value=user)
    repository.get_by_id = AsyncMock(return_value=user)

    async def approve(user_id):
        assert user_id == user.id
        if not user.signup_pending:
            return None
        user.signup_pending = False
        user.is_active = True
        return user

    repository.approve_signup = AsyncMock(side_effect=approve)
    monkeypatch.setattr(auth, "UserRepository", lambda session: repository)
    monkeypatch.setattr(admin, "UserRepository", lambda session: repository)
    verify = AsyncMock(return_value=True)
    monkeypatch.setattr(auth, "verify_password", verify)
    monkeypatch.setattr(auth, "append_audit_event", AsyncMock())
    approval_audit = AsyncMock()
    monkeypatch.setattr(admin, "append_audit_event", approval_audit)
    authorize = AsyncMock(side_effect=AdminRequired)
    monkeypatch.setattr(admin, "require_admin", authorize)
    session = MagicMock()
    session.rollback = AsyncMock()
    session.execute = AsyncMock()
    login = LoginRequest(email=user.email, password="one long password")
    request_id = uuid4().hex

    async def exercise_flow():
        with pytest.raises(auth.SignupPending):
            await auth.sign_in(session, login, request_id)
        session.add.assert_not_called()

        verify.return_value = False
        with pytest.raises(auth.AuthenticationFailed):
            await auth.sign_in(session, login, request_id)
        verify.return_value = True

        with pytest.raises(AdminRequired):
            await admin.approve_signup(session, "member-token", user.id, request_id)
        repository.approve_signup.assert_not_awaited()
        authorize.side_effect = None
        authorize.return_value = uuid4()

        result = await admin.approve_signup(session, "admin-token", user.id, request_id)
        assert not result.is_admin
        await admin.approve_signup(session, "admin-token", user.id, request_id)
        approval_audit.assert_awaited_once()
        assert (await auth.sign_in(session, login, request_id)).access_token
        session.add.assert_called_once()

    asyncio.run(exercise_flow())
