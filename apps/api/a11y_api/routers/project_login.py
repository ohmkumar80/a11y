"""The test-account login of a project (ADR 0036, US-230).

Managers of the project and organisation administrators can see its state, save it, test it, switch it and remove it. Saving and removing need the
person's password again. Nothing here ever returns the username, the password or anything typed into the site."""

import uuid

from a11y_core import org_storage, project_logins
from a11y_core.celery_app import celery_app
from a11y_core.db import tenant_session
from a11y_core.models import AuditLog
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from ..deps import current_principal, ensure_flag
from ..projects import domain_verified, load_project, problem, psession
from ..reauth import Reauth, confirm_identity
from ..security import Principal

router = APIRouter(tags=["projects"])


class LoginIn(Reauth):
    login_url: str = Field(max_length=2000)
    username: str | None = Field(None, max_length=200)  # blank on a change keeps the saved one
    password: str | None = Field(None, max_length=200)
    username_selector: str | None = Field(None, max_length=200)
    password_selector: str | None = Field(None, max_length=200)
    submit_selector: str | None = Field(None, max_length=200)
    success_selector: str | None = Field(None, max_length=200)
    screenshots: bool = False
    enabled: bool = True


class Switch(BaseModel):
    enabled: bool


async def _guard(p: Principal) -> None:
    from a11y_core import billing  # noqa: PLC0415

    await ensure_flag("projects", p)
    await ensure_flag("signed_in_audits", p)
    async with tenant_session(p.org_id) as db:
        plan_id = (await billing.load_subscription(db)).plan_id
        ent = await billing.entitlement(db, plan_id, project_logins.FEATURE)
    if not ent.enabled:
        raise problem(
            403,
            "Signed-in audits are not part of your plan.",
            code="not_in_plan",
            upgrade_url=billing.UPGRADE_PATH,
        )


def _refused(e: project_logins.LoginRefused):
    return problem(422, e.message, e.field or None, code=e.code)


@router.get("/projects/{project_id}/login")
async def get_login(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await _guard(p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "manager")
        state = await project_logins.public_state(db, project_id)
        verified = await domain_verified(db, project.host)
    return {
        "login": state,
        "site": project.host,
        "domain_verified": verified,
        "lock_after": project_logins.LOCK_AFTER,
    }


@router.put("/projects/{project_id}/login")
async def save_login(
    project_id: uuid.UUID, body: LoginIn, p: Principal = Depends(current_principal)
):
    await _guard(p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "manager")
        verified = await domain_verified(db, project.host)
    if not verified:
        raise problem(
            403,
            f"Confirm that you own {project.host} first (Settings tab, “Site and verification”). A login is only used on a site you have verified.",
            "login_url",
            code="domain_not_verified",
            host=project.host,
        )
    email = await confirm_identity(p, body)
    try:
        await project_logins.save(
            p.org_id,
            p.user_id,
            project_id,
            project.host,
            login_url=body.login_url,
            username=body.username,
            password=body.password,
            username_selector=body.username_selector,
            password_selector=body.password_selector,
            submit_selector=body.submit_selector,
            success_selector=body.success_selector,
            screenshots=body.screenshots,
            enabled=body.enabled,
        )
    except project_logins.LoginRefused as e:
        raise _refused(e) from None
    async with tenant_session(p.org_id) as db:
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.login_saved",
                detail={"project_id": str(project_id), "site": project.host},
            )
        )
    await org_storage.tell_admins(
        p.org_id,
        "Signed-in audits",
        f"The test-account login for {project.name} was saved.",
        email,
        f"login-saved-{project_id}-{uuid.uuid4().hex[:8]}",
    )
    async with psession(p) as db:
        return {"login": await project_logins.public_state(db, project_id)}


@router.post("/projects/{project_id}/login/test", status_code=status.HTTP_202_ACCEPTED)
async def test_login(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Signs in once and reads no page. It costs no credit. The page polls GET for the result."""
    await _guard(p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "manager")
    try:
        await project_logins.begin_test(p.org_id, p.user_id, project_id)
    except project_logins.LoginRefused as e:
        raise problem(409 if e.code != "too_many_tests" else 429, e.message, code=e.code) from None
    async with tenant_session(p.org_id) as db:
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.login_tested",
                detail={"project_id": str(project_id)},
            )
        )
    try:
        celery_app.send_task("web.login_test", args=[str(p.org_id), str(project_id)], queue="web")
    except Exception:  # noqa: BLE001
        await project_logins.record_result(p.org_id, project_id, False, "login_error")
        raise problem(
            503,
            "We could not start the test right now. Please try again shortly.",
            code="queue_unavailable",
        ) from None
    return {"testing": True, "site": project.host}


@router.patch("/projects/{project_id}/login")
async def switch_login(
    project_id: uuid.UUID, body: Switch, p: Principal = Depends(current_principal)
):
    """Switch it on or off. Off: audits no longer sign in unless asked to. The credentials are kept."""
    await _guard(p)
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager")
    if not await project_logins.set_enabled(p.org_id, p.user_id, project_id, body.enabled):
        raise problem(404, "This project has no login.")
    async with tenant_session(p.org_id) as db:
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.login_switched",
                detail={"project_id": str(project_id), "enabled": body.enabled},
            )
        )
    async with psession(p) as db:
        return {"login": await project_logins.public_state(db, project_id)}


@router.post("/projects/{project_id}/login/remove")
async def remove_login(
    project_id: uuid.UUID, body: Reauth, p: Principal = Depends(current_principal)
):
    """Deletes the saved credentials (a POST, because the password is sent with it)."""
    await _guard(p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "manager")
    email = await confirm_identity(p, body)
    if not await project_logins.remove(p.org_id, p.user_id, project_id):
        raise problem(404, "This project has no login.")
    async with tenant_session(p.org_id) as db:
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.login_removed",
                detail={"project_id": str(project_id), "site": project.host},
            )
        )
    await org_storage.tell_admins(
        p.org_id,
        "Signed-in audits",
        f"The test-account login for {project.name} was removed.",
        email,
        f"login-removed-{project_id}-{uuid.uuid4().hex[:8]}",
    )
    return {"removed": True}
