"""Super Admin: which organisations use their own storage or own AI models, how they are doing, and the switches that stop
either one (plan 3.22, ADR 0027). File content and keys are never shown here: only names, status and counts. Every cross-tenant
read is audit-logged."""

import uuid

from a11y_core import org_storage
from a11y_core.config import GuardrailError, Scope, get_config
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config.definitions import SLOT_KINDS, ByokConfig, SecurityKill
from a11y_core.db import admin_session
from a11y_core.models import AuditLog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import require_super_admin
from ..security import Principal

router = APIRouter(prefix="/admin/org-security", tags=["admin"])


def _models(raw: dict | None) -> list:
    """The organisation's own models from its stored setting (older saves are converted)."""
    try:
        return ByokConfig.model_validate(raw or {}).own_models
    except ValueError:
        return []


LATEST = (
    "SELECT DISTINCT ON (organization_id) organization_id, value FROM setting_versions "
    "WHERE key = :k AND scope = 'org' AND status = 'published' "
    "ORDER BY organization_id, published_at DESC, version DESC"
)


@router.get("")
async def overview(p: Principal = Depends(require_super_admin)):
    async with admin_session(
        actor_user_id=p.user_id, reason="enterprise security overview", action="admin.read"
    ) as db:
        orgs = {
            r.id: r.name
            for r in (await db.execute(text("SELECT id, name FROM organizations"))).all()
        }
        conns = {
            r.organization_id: r
            for r in (
                await db.execute(
                    text(
                        "SELECT c.organization_id, c.bucket, c.aws_region, c.endpoint_url, c.status, c.status_since, "
                        "c.write_enabled, c.last_test_at, c.last_test_ok, c.last_test_code, c.last_failure_at, "
                        "c.last_failure_code, "
                        "(SELECT count(*) FROM documents d WHERE d.organization_id = c.organization_id "
                        " AND d.storage_target = 'org' AND d.status <> 'DELETED') AS files "
                        "FROM org_storage_connections c"
                    )
                )
            ).all()
        }
        byok = {
            r.organization_id: r.value
            for r in (await db.execute(text(LATEST), {"k": "ai.byok"})).all()
        }
        kill = {
            r.organization_id: r.value
            for r in (await db.execute(text(LATEST), {"k": "security.kill"})).all()
        }
        errors = {
            (r.organization_id, r.provider_id): (r.ok, r.errors)
            for r in (
                await db.execute(
                    text(
                        "SELECT organization_id, provider_id, count(*) FILTER (WHERE status = 'ok') AS ok, "
                        "count(*) FILTER (WHERE status <> 'ok') AS errors FROM ai_usage "
                        "WHERE byok AND provider_id LIKE 'own-%' AND created_at > now() - interval '7 days' "
                        "GROUP BY organization_id, provider_id"
                    )
                )
            ).all()
        }
    ids = (
        set(conns)
        | {o for o, v in byok.items() if _models(v) or (v or {}).get("enabled")}
        | {o for o, v in kill.items() if v.get("storage") or v.get("models")}
    )
    out = []
    for oid in sorted(ids, key=lambda i: orgs.get(i, "")):
        c, b, k = conns.get(oid), byok.get(oid) or {}, kill.get(oid) or {}
        mods = [m for m in _models(b) if m.enabled]
        calls = sum(errors.get((oid, f"own-{m.id}"), (0, 0))[0] for m in mods)
        fails = sum(errors.get((oid, f"own-{m.id}"), (0, 0))[1] for m in mods)
        out.append(
            {
                "organization_id": str(oid),
                "organization": orgs.get(oid, "(deleted)"),
                "storage": None
                if c is None
                else {
                    "bucket": c.bucket,
                    "region": c.aws_region,
                    "endpoint": c.endpoint_url,
                    "status": c.status,
                    "write_enabled": c.write_enabled,
                    "last_test_at": c.last_test_at,
                    "last_test_ok": c.last_test_ok,
                    "last_failure_at": c.last_failure_at,
                    "last_failure_code": c.last_failure_code,
                    "files": int(c.files),
                },
                "models": {
                    "enabled": bool(b.get("enabled")),
                    "kinds": sorted({k for m in mods for k in m.kinds}, key=SLOT_KINDS.index),
                    "own_models_only": bool(b.get("own_models_only")),
                    "calls_7d": calls,
                    "errors_7d": fails,
                },
                "kill": {
                    "storage": bool(k.get("storage")),
                    "models": bool(k.get("models")),
                    "reason": k.get("reason", ""),
                },
            }
        )
    return {"items": out}


class KillIn(BaseModel):
    storage: bool
    models: bool
    reason: str = Field("", max_length=300)


@router.put("/{org_id}/kill")
async def set_kill(org_id: uuid.UUID, body: KillIn, p: Principal = Depends(require_super_admin)):
    """Switch an organisation's own storage and/or own AI models off (or back on). While storage is off nothing is read or
    written there and jobs fail with a reason; nothing moves to platform storage. While models are off the organisation's own
    models are not used; if it chose 'own models only', the AI step is skipped rather than using the platform's models."""
    if (body.storage or body.models) and not body.reason.strip():
        raise HTTPException(
            422, detail={"detail": "Say why you are switching it off.", "field": "reason"}
        )
    async with admin_session(
        actor_user_id=p.user_id, reason="security kill switch", action="admin.read"
    ) as db:
        found = (
            await db.execute(text("SELECT 1 FROM organizations WHERE id = :i"), {"i": org_id})
        ).first()
    if found is None:
        raise HTTPException(404, "No such organisation")
    try:
        row = await get_config().save(
            "security.kill",
            Scope.ORG,
            str(org_id),
            SecurityKill(**body.model_dump()).model_dump(mode="json"),
            comment=body.reason.strip() or "Switched back on",
            actor=p.user_id,
        )
    except GuardrailError as e:
        raise HTTPException(422, detail={"detail": str(e), "field": "reason"}) from None
    async with admin_session(
        actor_user_id=p.user_id, reason="security kill switch", action="admin.security_kill"
    ) as db:
        db.add(
            AuditLog(
                organization_id=org_id,
                actor_user_id=p.user_id,
                action="security.kill.changed",
                detail={"storage_off": body.storage, "models_off": body.models},
            )
        )
    await org_storage.tell_admins(
        org_id,
        "Storage and AI models",
        "The platform team changed a safety switch on your own "
        + (
            "storage and AI models"
            if body.storage and body.models
            else "storage"
            if body.storage
            else "AI models"
            if body.models
            else "storage and AI models (everything is switched back on)"
        )
        + (f": {body.reason.strip()}" if body.reason.strip() else "."),
        "The platform team",
        f"kill:{org_id}:{row.version}",
    )
    return {"version": row.version}
