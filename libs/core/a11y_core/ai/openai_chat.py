"""Adapter for every provider that speaks the OpenAI chat-completions wire format:
DeepSeek, OpenAI, Azure OpenAI and any ``openai_compatible`` endpoint (vLLM, Ollama, OpenRouter...).

Differences are data, not code: base URL, auth header and URL shape per provider *type*, plus
per-provider ``options`` an admin can set (see ``OPTIONS`` below). Failures become
``ProviderError`` (the gateway then falls back); error text never includes request or response
bodies, so prompts and credentials cannot leak into logs.
"""

from __future__ import annotations

import httpx

from ..config.definitions import AIModel, AIProvider
from .http import post_limited
from .types import CallParams, LLMRequest, ProviderAdapter, ProviderError, RawResult

DEFAULT_BASE_URL = {
    "openai": "https://api.openai.com/v1",
    "deepseek": "https://api.deepseek.com",
}
DEFAULT_AZURE_API_VERSION = "2024-10-21"

# Provider ``options`` an admin may set (all optional, all strings):
#   api_version        Azure only. Default 2024-10-21.
#   token_param        "max_tokens" (default) or "max_completion_tokens" (Azure/OpenAI o-series).
#   omit_temperature   "true" for models that reject a temperature (o-series, deepseek-reasoner).
OPTIONS = ("api_version", "token_param", "omit_temperature")


DEFAULT_RESPONSES_API_VERSION = "2025-04-01-preview"


def is_responses(provider: AIProvider) -> bool:
    """Newer models are served through the Responses API (POST .../responses) rather than Chat Completions."""
    return provider.options.get("api_style") == "responses"


def build_url(provider: AIProvider, model: AIModel) -> str:
    base = (provider.base_url or DEFAULT_BASE_URL.get(provider.type, "")).rstrip("/")
    if not base:
        raise ProviderError("provider has no base URL")
    if is_responses(provider):
        if provider.type == "azure_openai":
            version = provider.options.get("api_version") or DEFAULT_RESPONSES_API_VERSION
            return f"{base}/openai/responses?api-version={version}"
        return f"{base}/responses"
    if provider.type == "azure_openai":
        version = provider.options.get("api_version") or DEFAULT_AZURE_API_VERSION
        # For Azure the "model name" is the *deployment* name.
        return (
            f"{base}/openai/deployments/{model.model_name}/chat/completions?api-version={version}"
        )
    return f"{base}/chat/completions"


def build_headers(provider: AIProvider) -> dict[str, str]:
    key = provider.api_key.value() if provider.api_key.is_set else ""
    if provider.type == "azure_openai":
        return {"api-key": key, "content-type": "application/json"}
    h = {"content-type": "application/json"}
    if key:  # self-hosted endpoints may not need one
        h["authorization"] = f"Bearer {key}"
    return h


def _message(m) -> dict:
    if not m.images:
        return {"role": m.role, "content": m.content}
    parts: list[dict] = [{"type": "text", "text": m.content}]
    parts += [
        {"type": "image_url", "image_url": {"url": f"data:{media};base64,{data}"}}
        for media, data in m.images
    ]
    return {"role": m.role, "content": parts}


def _responses_item(m) -> dict:
    if not m.images:
        return {"role": m.role, "content": m.content}
    parts: list[dict] = [{"type": "input_text", "text": m.content}]
    parts += [
        {"type": "input_image", "image_url": f"data:{media};base64,{data}"}
        for media, data in m.images
    ]
    return {"role": m.role, "content": parts}


def build_responses_body(
    provider: AIProvider, model: AIModel, params: CallParams, req: LLMRequest
) -> dict:
    """Responses API body. No temperature is sent: the newer models served this way often refuse it. `store` is off so the
    provider does not keep the conversation for later retrieval."""
    body: dict = {
        "model": model.model_name,  # for Azure this is the deployment name
        "input": [_responses_item(m) for m in req.messages],
        "max_output_tokens": max(params.max_tokens, 16),
        "store": False,
    }
    if req.json_mode:
        body["text"] = {"format": {"type": "json_object"}}
    return body


def parse_responses(data: dict) -> tuple[str, int, int]:
    """(text, tokens in, tokens out) from a Responses API answer."""
    if data.get("error"):
        raise ProviderError("the provider reported an error")
    texts: list[str] = []
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue  # reasoning items and tool calls carry no answer text
        for c in item.get("content") or []:
            if c.get("type") == "refusal":
                raise ProviderError("declined by the provider")
            if c.get("type") in ("output_text", "text"):
                texts.append(str(c.get("text", "")))
    out = "".join(texts)
    usage = data.get("usage") or {}
    if not out and data.get("status") == "incomplete":
        raise ProviderError("the model ran out of room before it answered (allow a longer answer)")
    return out, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))


def error_hint(r) -> str:
    """The provider's own one-line reason for a refused request, so a setup mistake can be fixed. Only the `error.message` field
    is used, cut short; request bodies are never included."""
    try:
        msg = r.json().get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        return ""
    return f": {str(msg).strip().splitlines()[0][:200]}" if msg else ""


def build_body(provider: AIProvider, model: AIModel, params: CallParams, req: LLMRequest) -> dict:
    if is_responses(provider):
        return build_responses_body(provider, model, params, req)
    body: dict = {
        "messages": [_message(m) for m in req.messages],
        "stream": False,
    }
    if provider.type != "azure_openai":
        body["model"] = model.model_name
    if provider.options.get("omit_temperature", "").lower() != "true":
        body["temperature"] = params.temperature
    body[provider.options.get("token_param") or "max_tokens"] = params.max_tokens
    if req.json_mode:
        body["response_format"] = {"type": "json_object"}
    return body


class OpenAIChatAdapter(ProviderAdapter):
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport  # tests inject httpx.MockTransport

    async def complete(
        self, provider: AIProvider, model: AIModel, params: CallParams, req: LLMRequest
    ) -> RawResult:
        url = build_url(provider, model)
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(params.timeout_seconds, connect=10),
                follow_redirects=False,  # a redirect could carry the key to another host
            ) as client:
                r = await post_limited(
                    client,
                    url,
                    headers=build_headers(provider),
                    body=build_body(provider, model, params, req),
                )
        except httpx.HTTPError as e:
            raise ProviderError(f"network error: {type(e).__name__}") from None
        if r.status_code in (401, 403):
            raise ProviderError("authentication failed (check the API key)")
        if r.status_code == 404:
            raise ProviderError("not found (check base URL, deployment or model name)")
        if r.status_code == 429:
            raise ProviderError("rate limited")
        if r.status_code >= 400:
            raise ProviderError(f"provider returned HTTP {r.status_code}{error_hint(r)}")
        if is_responses(provider):
            try:
                text, tin, tout = parse_responses(r.json())
            except (ValueError, TypeError, AttributeError):
                raise ProviderError("unexpected response format") from None
            if not text:
                raise ProviderError("the model returned no text")
            return RawResult(text, tin, tout)
        try:
            data = r.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
            usage = data.get("usage") or {}
        except (ValueError, KeyError, IndexError, TypeError):
            raise ProviderError("unexpected response format") from None
        if choice.get("finish_reason") == "content_filter" and not text:
            raise ProviderError("blocked by the provider's content filter")
        return RawResult(
            text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        )

    async def test_connection(self, provider: AIProvider, model: AIModel | None = None) -> None:
        if model is None:
            raise ProviderError("add a model for this provider before testing")
        from .types import Message

        await self.complete(
            provider,
            model,
            CallParams(0.0, 8, 20),
            LLMRequest("code_fix", [Message("user", "Reply with the word ok.")], org_id=None),
        )
