from fastapi import Depends, HTTPException, Request, status

from .security import Principal, decode_access_token


def _decode(request: Request) -> Principal:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    p = decode_access_token(token) if scheme.lower() == "bearer" else None
    if p is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return p


def current_principal(request: Request) -> Principal:
    """A signed-in member of an organisation. Super Admins use /admin routes instead."""
    p = _decode(request)
    if p.org_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This endpoint is for organisation members")
    return p


def require_company_admin(p: Principal = Depends(current_principal)) -> Principal:
    if p.role != "COMPANY_ADMIN":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return p


def require_super_admin(request: Request) -> Principal:
    p = _decode(request)
    if p.role != "SUPER_ADMIN":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator access required")
    return p


async def require_reviewer(request: Request) -> Principal:
    """A platform reviewer (or the platform owner). Checked against the database on every request, so switching a reviewer
    off takes effect at once and not when their access token expires."""
    from a11y_core.db import admin_engine  # noqa: PLC0415
    from sqlalchemy import text  # noqa: PLC0415

    p = _decode(request)
    if p.role not in ("REVIEWER", "SUPER_ADMIN"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Reviewer access required")
    async with admin_engine().connect() as c:
        active = (
            await c.execute(text("SELECT is_active FROM users WHERE id = :i"), {"i": p.user_id})
        ).scalar()
    if not active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Reviewer access required")
    return p


async def flag_on(name: str, p: Principal) -> bool:
    """Whether a feature is on for this organisation and its plan, for parts of a screen that simply leave it out when it is off."""
    from a11y_core import billing, flags  # noqa: PLC0415
    from a11y_core.db import tenant_session  # noqa: PLC0415

    async with tenant_session(p.org_id) as db:
        plan_id = (await billing.load_subscription(db)).plan_id
    return await flags.enabled(name, org_id=p.org_id, plan_id=plan_id)


async def ensure_flag(name: str, p: Principal) -> None:
    """Refuse cleanly when an administrator has switched a feature off for this organisation or its plan."""
    if not await flag_on(name, p):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={
                "detail": "This feature is switched off for your account at the moment.",
                "code": "feature_disabled",
                "feature": name,
            },
        )
