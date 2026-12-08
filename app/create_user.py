"""Provision a local account interactively from an authorized shell."""

import argparse
import asyncio
import getpass
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from .core.config import Settings
from .core.passwords import hash_password
from .database.engine import build_engine
from .repositories.audit import append_audit_event
from .repositories.auth import UserRepository
from .schemas.audit import AuditEventCreate
from .schemas.auth import LoginRequest


async def create_user(payload: LoginRequest, is_admin: bool) -> None:
    encoded = await hash_password(payload.password.get_secret_value())
    engine = build_engine(Settings())
    try:
        sessions = async_sessionmaker(engine)
        async with sessions.begin() as session:
            user = await UserRepository(session).create({
                "email": payload.email.lower(), "password_hash": encoded, "is_admin": is_admin
            })
            await append_audit_event(session, AuditEventCreate(
                action="auth.provision_admin" if is_admin else "auth.provision", resource_id=str(user.id), outcome="success",
                request_id=uuid4().hex,
            ))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("--admin", action="store_true", help="Grant department administration")
    args = parser.parse_args()
    password = getpass.getpass("Password (at least 15 characters): ")
    if len(password) < 15 or password != getpass.getpass("Confirm password: "):
        parser.exit(1, "Password is too short or confirmation did not match.\n")
    try:
        asyncio.run(create_user(LoginRequest(email=args.email, password=password), args.admin))
    except ValidationError:
        parser.exit(1, "Invalid email or password length.\n")
    except IntegrityError:
        parser.exit(1, "An account with that email already exists.\n")
    print("Account created.")
