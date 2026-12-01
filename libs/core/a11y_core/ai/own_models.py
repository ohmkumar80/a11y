"""An organisation's own AI models, one per kind of input (plan 3.22, ADR 0027).

A slot is the simple thing an administrator fills in: a provider type, an address when the provider needs one, a key and a
model name. The gateway turns each slot into an ordinary provider and model (`own-text`, `own-image`, ...) so everything else
(routing, metering, fallbacks, the data policy) works unchanged. A text slot serves tasks that need text; an image slot serves
tasks that need vision; audio and video slots serve no task yet (Phase 4) but can be saved and tested now.

Nothing here talks to a provider directly except the sample call in `test_slot`, which goes through the same adapters and the
same address checks as real work."""

from __future__ import annotations

import base64
import struct
import time
import zlib

import httpx

from ..config.definitions import (
    SLOT_PREFIX,
    AIModel,
    AIProvider,
    OwnDefaults,
    OwnModel,
    effective_defaults,
)
from ..ssrf import BlockedTarget, check_customer_endpoint
from .adapters import ADAPTERS
from .http import get_limited
from .types import CallParams, LLMRequest, Message, ProviderError

# Tests put a mock transport here; real calls leave it None.
_transport: httpx.AsyncBaseTransport | None = None

# What each kind of input lets a model do for a task. Audio and video serve no task yet.
KIND_CAPS: dict[str, list[str]] = {
    "text": ["text", "json", "tools"],
    "image": ["vision"],
    "audio": [],
    "video": [],
}
KIND_LABELS = {"text": "Text", "image": "Image", "audio": "Audio", "video": "Video"}
SLOT_LABELS = KIND_LABELS
KIND_ORDER = ("text", "image", "audio", "video")


def provider_id(model_id: str) -> str:
    return f"{SLOT_PREFIX}{model_id}"


def is_slot_provider(pid: str) -> bool:
    return pid.startswith(SLOT_PREFIX)


def model_objects(m: OwnModel) -> tuple[AIProvider, AIModel]:
    """The provider and model one of the organisation's models stands for. A model that handles text and pictures is ONE model
    with both abilities, so it is set up once and can serve either."""
    pid = provider_id(m.id)
    caps: list[str] = []
    for kind in m.kinds:
        caps += [c for c in KIND_CAPS[kind] if c not in caps]
    provider = AIProvider(
        id=pid,
        type=m.provider_type,  # type: ignore[arg-type]
        display_name=m.name or m.id,
        base_url=m.base_url or None,
        api_key=m.api_key,
        options=dict(m.options),
        is_enabled=m.enabled,
    )
    model = AIModel(
        id=pid,
        provider_id=pid,
        model_name=m.model_name,
        capabilities=caps,  # type: ignore[arg-type]
        context_window=8192,
        is_enabled=m.enabled,
    )
    return provider, model


def catalogue(
    own: list[OwnModel], chosen: OwnDefaults
) -> tuple[list[str], dict[str, AIModel], dict[str, AIProvider]]:
    """(model ids in the order to try, models by id, providers by id) for the gateway. The default for each kind comes first, so
    text work goes to the default text model and picture work to the default image model; the rest follow as fallbacks, and the
    gateway skips any that cannot do the task at hand."""
    defaults = effective_defaults(own, chosen)
    first = [defaults[k] for k in KIND_ORDER if defaults[k]]
    ids = list(dict.fromkeys([*first, *[m.id for m in own if m.enabled]]))
    by_id = {m.id: m for m in own}
    order, models, providers = [], {}, {}
    for mid in ids:
        p, m = model_objects(by_id[mid])
        order.append(m.id)
        models[m.id], providers[p.id] = m, p
    return order, models, providers


async def guard_endpoint(provider: AIProvider) -> None:
    """Before any call to an address the customer typed: it must still resolve only to public addresses. Raises
    ProviderError so the gateway treats it like any other failed provider."""
    if provider.type not in ("openai_compatible", "anthropic") or not provider.base_url:
        return
    try:
        await check_customer_endpoint(provider.base_url)
    except BlockedTarget:
        raise ProviderError("the address is not allowed (public HTTPS addresses only)") from None


# --- test calls --------------------------------------------------------------------------------------------------


def _tiny_png(w: int = 16, h: int = 16, rgb: tuple[int, int, int] = (200, 30, 30)) -> str:
    """A small solid-colour PNG, built without any imaging library. Base64."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode()


async def _models_probe(provider: AIProvider, model: AIModel) -> dict:
    """Audio and video have no feature yet, so there is no sample clip to send. Prove instead that the address and key work
    and that the model exists, by asking the provider for its model list."""
    base = (provider.base_url or "").rstrip("/")
    if provider.type == "anthropic":
        url = (base or "https://api.anthropic.com") + "/v1/models"
        headers = {
            "x-api-key": provider.api_key.value(),
            "anthropic-version": provider.options.get("anthropic_version") or "2023-06-01",
        }
    elif provider.type == "azure_openai":
        return {
            "ok": True,
            "checked": "saved",
            "detail": "Saved. Azure OpenAI cannot be checked without a sample clip; the check arrives with the feature.",
        }
    else:
        from .openai_chat import DEFAULT_BASE_URL  # noqa: PLC0415

        base = base or DEFAULT_BASE_URL.get(provider.type, "")
        url = f"{base}/models"
        headers = (
            {"authorization": f"Bearer {provider.api_key.value()}"}
            if provider.api_key.is_set
            else {}
        )
    try:
        async with httpx.AsyncClient(
            transport=_transport, timeout=httpx.Timeout(15, connect=8), follow_redirects=False
        ) as c:
            r = await get_limited(c, url, headers=headers)
    except httpx.HTTPError as e:
        raise ProviderError(f"network error: {type(e).__name__}") from None
    if r.status_code in (401, 403):
        raise ProviderError("authentication failed (check the API key)")
    if r.status_code >= 400:
        raise ProviderError(f"the provider returned HTTP {r.status_code}")
    names: set[str] = set()
    try:
        for item in r.json().get("data", []):
            if isinstance(item, dict) and item.get("id"):
                names.add(str(item["id"]))
    except (ValueError, AttributeError):
        pass
    if names and model.model_name not in names:
        return {
            "ok": True,
            "checked": "connection",
            "detail": f"Connected, but the provider does not list a model called {model.model_name}. Check the name.",
            "warning": True,
        }
    return {
        "ok": True,
        "checked": "connection",
        "detail": "Connected. The sample audio or video call arrives with the feature that uses it.",
    }


async def _test_kind(provider: AIProvider, model: AIModel, kind: str) -> dict:
    t0 = time.perf_counter()

    def took() -> int:
        return int((time.perf_counter() - t0) * 1000)

    try:
        await guard_endpoint(provider)
        if kind in ("audio", "video"):
            return {**(await _models_probe(provider, model)), "latency_ms": took()}
        adapter = ADAPTERS[provider.type]
        if kind == "image":
            msg = Message(
                "user",
                "What is the main colour of this image? Answer with one word.",
                images=(("image/png", _tiny_png()),),
            )
        else:
            msg = Message("user", "Reply with the single word: ready")
        req = LLMRequest("alt_text" if kind == "image" else "code_fix", [msg], org_id=None)
        raw = await adapter.complete(provider, model, CallParams(0.0, 512, 60), req)
    except ProviderError as e:
        return {"ok": False, "detail": str(e) or "The call failed.", "latency_ms": took()}
    except Exception:  # noqa: BLE001 - a test must report, never crash the page
        return {"ok": False, "detail": "The call failed unexpectedly.", "latency_ms": took()}
    return {
        "ok": True,
        "checked": "sample_call",
        "detail": "Connected. The model answered a sample request.",
        "sample": raw.text.strip()[:80],
        "tokens_in": raw.tokens_in,
        "tokens_out": raw.tokens_out,
        "cost_usd": 0,
        "latency_ms": took(),
    }


async def test_model(m: OwnModel) -> dict:
    """Test every kind the model is ticked for: a small real call for text and image, a connection check for audio and video.
    Never raises. The result lists each kind, so one test shows exactly what works."""
    provider, model = model_objects(m)
    if not provider.api_key.is_set and m.provider_type != "openai_compatible":
        return {
            "ok": False,
            "results": [
                {"kind": k, "ok": False, "detail": "Enter the API key first."} for k in m.kinds
            ],
        }
    results = []
    for kind in KIND_ORDER:
        if kind in m.kinds:
            results.append({"kind": kind, **(await _test_kind(provider, model, kind))})
    return {"ok": all(r["ok"] for r in results), "results": results}
