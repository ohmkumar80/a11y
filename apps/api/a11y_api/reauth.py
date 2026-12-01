"""Ask the person to prove it is still them before a risky change (plan 3.22, ADR 0027).

Changing where an organisation's files live, or which AI sees them, is exactly what a stolen session would do first. So these
changes need the signed-in person's password again (and a current two-step code if they have two-step verification on), in the
same request. Wrong attempts are counted in the audit log, and after five in fifteen minutes the person has to wait."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from a11y_core.db import tenant_session
from a11y_core.models import AuditLog, User
from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .security import Principal, verify_password

MAX_WRONG = 5
WINDOW = timedelta(minutes=15)


class Reauth(BaseModel):
    """Fields every risky change carries."""

    current_password: str = Field(min_length=1, max_length=256)
    mfa_code: str = Field("", max_length=32)


def _problem(http: int, msg: str, field: str, **extra) -> HTTPException:
    return HTTPException(http, detail={"detail": msg, "field": field, **extra})


async def confirm_identity(p: Principal, who: Reauth) -> str:
    """Raises 422 (wrong password or code) or 429 (too many tries). Returns the person's email address."""
    async with tenant_session(p.org_id) as db:
        user = (await db.execute(select(User).where(User.id == p.user_id))).scalar_one_or_none()
        if user is None or not user.is_active:
            raise _problem(status.HTTP_401_UNAUTHORIZED, "Sign in again.", "")
        wrong = (
            await db.execute(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.actor_user_id == p.user_id,
                    AuditLog.action == "security.reauth_failed",
                    AuditLog.created_at > datetime.now(UTC) - WINDOW,
                )
            )
        ).scalar_one()
    if wrong >= MAX_WRONG:
        raise _problem(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many incorrect passwords. Wait fifteen minutes and try again.",
            "current_password",
            code="reauth_locked",
        )
    if not verify_password(who.current_password, user.hashed_password):
        async with tenant_session(p.org_id) as db:
            db.add(
                AuditLog(
                    organization_id=p.org_id,
                    actor_user_id=p.user_id,
                    action="security.reauth_failed",
                    detail={},
                )
            )
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That password is not correct.",
            "current_password",
            code="reauth_failed",
        )
    if user.mfa_enabled_at is not None:
        from .routers.mfa import _check  # noqa: PLC0415

        if not who.mfa_code.strip() or not await _check(user, who.mfa_code):
            raise _problem(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Enter the current code from your authenticator app.",
                "mfa_code",
                code="reauth_mfa",
            )
    return user.email
