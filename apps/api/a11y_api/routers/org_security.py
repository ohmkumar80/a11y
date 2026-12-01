"""Enterprise security settings for an organisation: own storage and own AI models, in one place (plan 3.22, ADR 0027).

Only the organisation's administrator can use these routes. Anything that changes where files live or which AI sees them
asks the person for their password again (and a two-step code when they use one), is written to the audit log and is emailed to
the organisation's administrators. Secrets are write-only: no route here ever returns one."""

import re
import uuid

from a11y_core import billing, data_policy, org_storage
from a11y_core.ai import get_gateway
from a11y_core.ai.own_models import SLOT_LABELS
from a11y_core.ai.own_models import test_model as run_model_test
from a11y_core.config import GuardrailError, Scope, get_config, redact
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config.definitions import BYOK_TYPES, SLOT_KINDS, ByokConfig, effective_defaults
from a11y_core.config.registry import public_schema, strip_untrusted
from a11y_core.db import tenant_session
from a11y_core.models import AuditLog
from a11y_core.ssrf import BlockedTarget, check_customer_endpoint
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import text

from ..deps import require_company_admin
from ..reauth import Reauth, confirm_identity
from ..security import Principal

router = APIRouter(prefix="/org/security", tags=["org"])

BUCKET = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
REGION = re.compile(r"^[a-z0-9-]{2,30}$")
KEYCHARS = re.compile(r"^[\x21-\x7e]+$")


def _problem(http: int, msg: str, field: str | None = None, **extra) -> HTTPException:
    return HTTPException(http, detail={"detail": msg, "field": field, **extra})


# --- the hub -------------------------------------------------------------------------------------------------

ACTIONS = {
    "security.storage.connected": "Connected own storage",
    "security.storage.disconnected": "Disconnected own storage",
    "security.storage.tested": "Tested the storage connection",
    "security.storage.test_run": "Tried a storage connection",
    "security.storage.test_failed": "A storage connection test failed",
    "security.storage.failed": "The storage connection failed",
    "security.models.changed": "Changed AI model settings",
    "security.models.tested": "Tested an AI model",
    "security.reauth_failed": "A wrong password was entered for a security change",
    "security.kill.changed": "The platform team changed a safety switch",
    "data_policy.changed": "Changed the data policy",
}


def _describe(action: str, d: dict) -> str:
    base = ACTIONS.get(action, action)
    bits = []
    if d.get("bucket"):
        bits.append(f"bucket {d['bucket']}")
    if d.get("kind"):
        bits.append(f"{SLOT_LABELS.get(d['kind'], d['kind']).lower()} model")
    if d.get("code") and d.get("code") != "ok":
        bits.append(f"reason: {d['code'].replace('_', ' ')}")
    if d.get("model"):
        bits.append(f"model {d['model']}")
    if action == "security.models.changed" and d.get("slots") is not None:
        bits.append("kinds set: " + (", ".join(d["slots"]) or "none"))
        if d.get("own_models_only"):
            bits.append("own models only")
    return base + (" (" + "; ".join(bits) + ")" if bits else "")


async def _activity(org_id: uuid.UUID, limit: int = 30) -> list[dict]:
    async with tenant_session(org_id) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT a.created_at, a.action, a.detail, u.email AS actor FROM audit_log a "
                    "LEFT JOIN users u ON u.id = a.actor_user_id "
                    "WHERE a.action LIKE 'security.%' OR a.action = 'data_policy.changed' "
                    "ORDER BY a.created_at DESC LIMIT :n"
                ),
                {"n": limit},
            )
        ).all()
    return [
        {
            "at": r.created_at,
            "what": _describe(r.action, r.detail or {}),
            "action": r.action,
            "who": r.actor or "The platform",
        }
        for r in rows
    ]


async def _audit(p: Principal, action: str, **detail) -> None:
    async with tenant_session(p.org_id) as db:
        db.add(
            AuditLog(
                organization_id=p.org_id, actor_user_id=p.user_id, action=action, detail=detail
            )
        )


async def _storage_card(org_id: uuid.UUID) -> dict:
    eligible = await org_storage.entitled(org_id)
    st = await org_storage.public_state(org_id)
    if not eligible and not st["connected"]:
        state, label = "not_in_plan", "Not on your plan"
    elif st["killed"]:
        state, label = "switched_off", "Switched off by the platform team"
    elif not st["connected"]:
        state, label = "not_set_up", "Not set up"
    elif not st["write_enabled"]:
        state, label = "disconnected", "Disconnected"
    elif not eligible:
        state, label = "warning", "Warning: your plan no longer includes this"
    elif st["status"] == "FAILING":
        state, label = "warning", "Warning: cannot reach your bucket"
    else:
        state, label = "healthy", "Connected and healthy"
    return {
        "eligible": eligible,
        "state": state,
        "label": label,
        "bucket": st.get("bucket"),
        "last_test": st.get("last_test"),
        "files_held": st["files_held"],
    }


async def _model_usage(org_id: uuid.UUID) -> dict[str, dict]:
    async with tenant_session(org_id) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT provider_id, count(*) FILTER (WHERE status = 'ok') AS ok, "
                    "count(*) FILTER (WHERE status <> 'ok') AS errors, "
                    "coalesce(sum(tokens_in + tokens_out), 0) AS tokens FROM ai_usage "
                    "WHERE byok AND provider_id LIKE 'own-%' AND created_at >= date_trunc('month', now()) "
                    "GROUP BY provider_id"
                )
            )
        ).all()
    return {
        r.provider_id.removeprefix("own-"): {
            "calls": int(r.ok),
            "errors": int(r.errors),
            "tokens": int(r.tokens),
        }
        for r in rows
    }


async def _models_card(org_id: uuid.UUID) -> dict:
    eligible = await get_gateway().byok_entitled(org_id)
    cfg = (await get_config().effective("ai.byok", org_id=org_id)).value
    killed = bool((await get_config().effective("security.kill", org_id=org_id)).value.models)
    usage = await _model_usage(org_id)
    kinds = sorted(
        {k for m in cfg.own_models if m.enabled for k in m.kinds}, key=lambda k: SLOT_KINDS.index(k)
    )
    if not eligible:
        state, label = "not_in_plan", "Not on your plan"
    elif killed:
        state, label = "switched_off", "Switched off by the platform team"
    elif not cfg.enabled or not (kinds or cfg.model_order):
        state, label = "not_set_up", "Not set up"
    elif any(u["errors"] > u["calls"] for u in usage.values()):
        state, label = "warning", "Warning: your model is failing more often than it works"
    else:
        state, label = "healthy", "In use"
    return {
        "eligible": eligible,
        "state": state,
        "label": label,
        "kinds": kinds,
        "own_models_only": cfg.own_models_only and cfg.enabled,
    }


@router.get("")
async def hub(p: Principal = Depends(require_company_admin)):
    eff = await data_policy.effective(p.org_id)
    return {
        "storage": await _storage_card(p.org_id),
        "models": await _models_card(p.org_id),
        "data_policy": {
            "retention_days": eff.retention_days,
            "region": eff.region.label,
            "ai_on_documents": eff.ai_on_documents,
            "allow_human_review": eff.allow_human_review,
        },
        "activity": await _activity(p.org_id, 15),
        "upgrade_url": billing.UPGRADE_PATH,
    }


@router.get("/activity")
async def activity(p: Principal = Depends(require_company_admin)):
    return {"items": await _activity(p.org_id, 100)}


# --- own storage ---------------------------------------------------------------------------------------------


class StorageFields(BaseModel):
    bucket: str = Field(max_length=63)
    aws_region: str = Field(max_length=30)
    endpoint_url: str | None = Field(None, max_length=300)
    access_key_id: str | None = Field(None, max_length=128)
    secret_access_key: str | None = Field(None, max_length=256)

    @field_validator("bucket")
    @classmethod
    def _bucket(cls, v: str) -> str:
        v = v.strip().lower()
        if not BUCKET.match(v) or ".." in v:
            raise ValueError("Enter the bucket name only, like acme-accessibility-files.")
        return v

    @field_validator("aws_region")
    @classmethod
    def _region(cls, v: str) -> str:
        v = v.strip().lower()
        if not REGION.match(v):
            raise ValueError("Enter the region, like eu-west-1 or ap-south-1.")
        return v

    @field_validator("endpoint_url")
    @classmethod
    def _endpoint(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @field_validator("access_key_id", "secret_access_key")
    @classmethod
    def _key(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        if not KEYCHARS.match(v) or len(v) < 8:
            raise ValueError("That does not look like an access key. Copy it again without spaces.")
        return v


class StoragePut(StorageFields, Reauth):
    pass


class DisconnectIn(Reauth):
    pass


def _refused(e: org_storage.StorageRefused) -> HTTPException:
    code = 403 if e.code in ("not_in_plan", "disabled_by_platform") else 422
    return _problem(code, e.message, e.field or None, code=e.code)


async def _storage_view(org_id: uuid.UUID) -> dict:
    card = await _storage_card(org_id)
    st = await org_storage.public_state(org_id)
    return {**st, "eligible": card["eligible"], "state": card["state"], "label": card["label"]}


@router.get("/storage")
async def storage(p: Principal = Depends(require_company_admin)):
    out = await _storage_view(p.org_id)
    out["upgrade_url"] = billing.UPGRADE_PATH
    out["messages"] = org_storage.MESSAGES
    return out


@router.put("/storage")
async def save_storage(body: StoragePut, p: Principal = Depends(require_company_admin)):
    """Test the connection and, only if it passes, save it. A failed test saves nothing and returns what went wrong."""
    email = await confirm_identity(p, body)
    try:
        result = await org_storage.connect(
            p.org_id,
            p.user_id,
            email,
            bucket=body.bucket,
            region=body.aws_region,
            endpoint=body.endpoint_url,
            access_key=body.access_key_id,
            secret_key=body.secret_access_key,
        )
    except org_storage.StorageRefused as e:
        raise _refused(e) from None
    return {"saved": result.ok, "test": result.public(), "storage": await _storage_view(p.org_id)}


class StorageTestIn(StorageFields):
    pass


@router.post("/storage/test")
async def test_storage(body: StorageTestIn, p: Principal = Depends(require_company_admin)):
    """Try the connection exactly as typed (or the saved one, when no new key is given and the place is unchanged). Changes
    nothing. Limited to ten tries in five minutes per organisation."""
    if not await org_storage.entitled(p.org_id):
        raise _problem(
            403, "Using your own storage is part of the Enterprise plan.", code="not_in_plan"
        )
    if await org_storage.killed(p.org_id):
        raise _problem(
            403, org_storage.MESSAGES["disabled_by_platform"], code="disabled_by_platform"
        )
    async with tenant_session(p.org_id) as db:
        recent = (
            await db.execute(
                text(
                    "SELECT count(*) FROM audit_log WHERE action = 'security.storage.test_run' "
                    "AND created_at > now() - interval '5 minutes'"
                )
            )
        ).scalar_one()
        if recent >= 10:
            raise _problem(
                429, "Too many tests. Wait a few minutes and try again.", code="rate_limited"
            )
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="security.storage.test_run",
                detail={"bucket": body.bucket},
            )
        )
    saved = await org_storage.get_connection(p.org_id)
    same = (
        saved is not None
        and saved.bucket == body.bucket
        and saved.aws_region == body.aws_region
        and (saved.endpoint_url or None) == body.endpoint_url
    )
    if body.access_key_id and body.secret_access_key:
        result = await org_storage.run_test(
            p.org_id,
            bucket=body.bucket,
            region=body.aws_region,
            endpoint=body.endpoint_url,
            access_key=body.access_key_id,
            secret_key=body.secret_access_key,
        )
    elif same:
        result = await org_storage.retest(p.org_id, p.user_id)
    else:
        raise _problem(
            422,
            "Enter the access key and secret to test this bucket.",
            "access_key_id",
            code="key_needed",
        )
    return {"test": result.public(), "storage": await _storage_view(p.org_id)}


@router.post("/storage/disconnect")
async def disconnect_storage(body: DisconnectIn, p: Principal = Depends(require_company_admin)):
    email = await confirm_identity(p, body)
    try:
        held = await org_storage.disconnect(p.org_id, p.user_id, email)
    except org_storage.StorageRefused as e:
        raise _refused(e) from None
    return {"files_held": held, "storage": await _storage_view(p.org_id)}


# --- own AI models -------------------------------------------------------------------------------------------


class ModelsPut(Reauth):
    value: dict


class SlotTestIn(BaseModel):
    model_id: str = Field(max_length=40)


async def _models_view(org_id: uuid.UUID) -> dict:
    eligible = await get_gateway().byok_entitled(org_id)
    out: dict = {
        "eligible": eligible,
        "upgrade_url": billing.UPGRADE_PATH,
        "provider_types": list(BYOK_TYPES),
        "kinds": [{"id": k, "label": SLOT_LABELS[k]} for k in SLOT_KINDS],
    }
    card = await _models_card(org_id)
    out |= {"state": card["state"], "label": card["label"]}
    if not eligible:
        return out
    e = await get_config().effective("ai.byok", org_id=org_id)
    out |= {
        "schema": public_schema(ByokConfig),
        "version": e.version,
        "value": redact(e.value.model_dump(mode="json", by_alias=True)),
        "usage": await _model_usage(org_id),
    }
    return out


@router.get("/models")
async def models(p: Principal = Depends(require_company_admin)):
    return await _models_view(p.org_id)


async def check_endpoints(cfg: ByokConfig) -> None:
    """Resolve every address the organisation typed: a name that points at a private address is refused when it is saved."""
    for i, m in enumerate(cfg.own_models):
        if m.provider_type in ("openai_compatible", "anthropic") and m.base_url:
            try:
                await check_customer_endpoint(m.base_url)
            except BlockedTarget as e:
                raise _problem(422, e.message, f"own_models.{i}.base_url") from None
    for i, pr in enumerate(cfg.providers):
        if pr.type in ("openai_compatible", "anthropic") and pr.base_url:
            try:
                await check_customer_endpoint(pr.base_url)
            except BlockedTarget as e:
                raise _problem(422, e.message, f"providers.{i}.base_url") from None


@router.put("/models")
async def save_models(body: ModelsPut, p: Principal = Depends(require_company_admin)):
    if not await get_gateway().byok_entitled(p.org_id):
        raise billing.FeatureNotInPlan(
            "Using your own AI models is part of the Enterprise plan.",
            feature="byok_ai",
            upgrade_url=billing.UPGRADE_PATH,
        )
    email = await confirm_identity(p, body)
    try:
        parsed = ByokConfig.model_validate(strip_untrusted(body.value))
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"])
        raise _problem(
            422, str(first["msg"]).removeprefix("Value error, "), loc or "value"
        ) from None
    await check_endpoints(parsed)
    try:
        row = await get_config().save(
            "ai.byok",
            Scope.ORG,
            str(p.org_id),
            body.value,
            comment="Updated by an organisation administrator",
            actor=p.user_id,
        )
    except GuardrailError as e:
        raise _problem(422, str(e), "value") from None
    kinds = sorted(
        {k for m in parsed.own_models if m.enabled for k in m.kinds},
        key=lambda k: SLOT_KINDS.index(k),
    )
    await _audit(
        p,
        "security.models.changed",
        models=[m.id for m in parsed.own_models],
        slots=kinds,
        defaults={
            k: v for k, v in effective_defaults(parsed.own_models, parsed.defaults).items() if v
        },
        enabled=parsed.enabled,
        own_models_only=parsed.own_models_only,
        only_tasks=list(parsed.only_tasks),
        version=row.version,
    )
    await org_storage.tell_admins(
        p.org_id,
        "AI models",
        "Your organisation's own AI model settings changed"
        + (f" (kinds set: {', '.join(kinds)})." if kinds else ".")
        + (" Only your own models are used." if parsed.enabled and parsed.own_models_only else ""),
        email,
        f"models.changed:{p.org_id}:{row.version}",
    )
    return {"version": row.version, "models": await _models_view(p.org_id)}


@router.post("/models/test")
async def test_model(body: SlotTestIn, p: Principal = Depends(require_company_admin)):
    """Test one saved model for every kind it is ticked for: a small real call for text and image, a connection check for audio
    and video. The result lists each kind."""
    if not await get_gateway().byok_entitled(p.org_id):
        raise billing.FeatureNotInPlan(
            "Using your own AI models is part of the Enterprise plan.",
            feature="byok_ai",
            upgrade_url=billing.UPGRADE_PATH,
        )
    cfg = (await get_config().effective("ai.byok", org_id=p.org_id)).value
    model = next((m for m in cfg.own_models if m.id == body.model_id), None)
    if model is None:
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            "Save your changes first, then test the model.",
            "model_id",
            code="not_saved",
        )
    if bool((await get_config().effective("security.kill", org_id=p.org_id)).value.models):
        raise _problem(403, "Your own AI models have been switched off by the platform team.")
    result = await run_model_test(model)
    await _audit(p, "security.models.tested", model=model.id, ok=result["ok"])
    return result
