"""Declared settings. Add new ones here (or beside the feature that owns them, imported from
here); the admin API and forms pick them up automatically."""

from __future__ import annotations

from typing import Literal
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel, Field, model_validator

from .registry import GuardrailError, Scope, Secret, SettingDef, register

# --- billing ------------------------------------------------------------------------------


class TrialPolicy(BaseModel):
    length_days: int = Field(14, ge=1, le=365, description="Length of a new organisation's trial")
    plan_id: str = Field(
        "TRIAL", min_length=1, max_length=64, description="Plan active during the trial"
    )
    grace_days: int = Field(
        0, ge=0, le=90, description="Extra days of full access after the trial ends"
    )
    after_expiry: Literal["LOCKED_READ_ONLY"] = "LOCKED_READ_ONLY"
    reminder_days_before: list[int] = Field(default_factory=lambda: [3, 1])


register(
    SettingDef(
        key="billing.trial",
        model=TrialPolicy,
        default=TrialPolicy(),
        description="Trial length, plan, grace period and what happens at expiry.",
        scopes=frozenset({Scope.GLOBAL, Scope.ORG}),  # org scope = a negotiated longer trial
        tags=("billing",),
    )
)

# --- AI providers, models, task routing (PROJECT_PLAN 3.11.2) --------------------------------

PROVIDER_TYPES = (
    "openai",
    "azure_openai",
    "anthropic",
    "bedrock",
    "gemini",
    "deepseek",
    "mistral",
    "groq",
    "openai_compatible",
    "fake",
)
CAPABILITIES = ("text", "vision", "json", "tools")
# Tasks are code (a feature must exist to use one); which model serves them is data.
AI_TASKS: dict[str, tuple[str, ...]] = {
    "code_fix": ("text",),
    "code_fix_escalate": (
        "text",
    ),  # a stronger model, tried once when the light one could not produce a valid fix
    "code_fix_validate": (
        "text",
    ),  # an independent reviewer (ideally another provider) that reads the fix
    "vision_audit": ("vision",),
    "alt_text": ("vision",),
    "mathml": ("text",),
    "ad_script": ("vision",),
    "vpat_narrative": ("text",),
    "focus_anomaly": ("text",),
    "doc_layout": ("vision",),
    # Checks one suspected screen reader problem against a picture of the element (ADR 0037). Customer page content.
    "sr_verify": ("vision",),
    # Summarises what changed between two screen reader audits (ADR 0037). Customer page content.
    "sr_diff_summary": ("text",),
    # Drafts for the guided document fix (ADR 0026): a title, a language, slide titles, and alternative text written from the
    # words around an image when no vision model is available. Alternative text from the picture itself uses `alt_text`.
    "doc_fix_suggest": ("text",),
    # The AI tools hub (plan 3.23). One task per tool, so an administrator can give each its own model.
    "tool_text": ("text",),
    "tool_translate": ("text",),
    "tool_edit": ("text",),
    "tool_prompt": ("text",),
    "tool_assessment": ("text",),
    "tool_standards": ("text",),
}


# Tasks whose input IS a customer's document. The gateway applies the organisation's data policy to these whatever the
# caller says, so a future feature cannot forget to ask (ADR 0024). Other tasks opt in with `data_class="customer_document"`.
DOCUMENT_TASKS = frozenset({"doc_layout", "doc_fix_suggest"})


class DataPolicy(BaseModel):
    zero_retention: bool = False
    processing_regions: list[str] = Field(default_factory=list, description="e.g. ['us','eu','in']")
    gov_approved: bool = False


class AIProvider(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    type: Literal[PROVIDER_TYPES]  # type: ignore[valid-type]
    display_name: str = Field(max_length=100)
    base_url: str | None = Field(None, max_length=500)
    region: str | None = Field(None, max_length=50)
    api_key: Secret = Field(default_factory=Secret)
    # Provider-specific: azure api_version/deployment, bedrock role arn, ...
    options: dict[str, str] = Field(default_factory=dict)
    data_policy: DataPolicy = Field(default_factory=DataPolicy)
    is_enabled: bool = True


class AIProviders(BaseModel):
    items: list[AIProvider] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self):
        ids = [p.id for p in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Provider ids must be unique.")
        return self


class AIModel(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{0,59}$")
    provider_id: str
    model_name: str = Field(max_length=200, description="The provider's own model/deployment name")
    capabilities: list[Literal[CAPABILITIES]] = Field(default_factory=lambda: ["text"])  # type: ignore[valid-type]
    context_window: int = Field(8192, ge=1)
    input_cost_per_1m: float = Field(0, ge=0, description="USD per million input tokens")
    output_cost_per_1m: float = Field(0, ge=0)
    is_enabled: bool = True
    tier: Literal["LIGHT", "STANDARD", "PREMIUM"] = Field(
        "STANDARD",
        description="How capable and costly this model is. Light: routine work; Standard: component-level fixes; "
        "Premium: validation and hard reasoning.",
    )


class AIModels(BaseModel):
    items: list[AIModel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self):
        ids = [m.id for m in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Model ids must be unique.")
        return self


class AIRoute(BaseModel):
    """Which model serves a task, and what to try if it fails."""

    primary_model_id: str | None = None  # None => task not configured => deterministic only
    fallback_model_ids: list[str] = Field(default_factory=list, max_length=5)
    temperature: float = Field(0.0, ge=0, le=2)
    max_tokens: int = Field(1024, ge=1, le=200_000)
    timeout_seconds: int = Field(60, ge=1, le=900)
    monthly_budget_usd: float | None = Field(
        None, ge=0, description="Cap per organisation; empty = none"
    )

    @model_validator(mode="after")
    def _chain(self):
        chain = [m for m in [self.primary_model_id, *self.fallback_model_ids] if m]
        if len(chain) != len(set(chain)):
            raise ValueError("A model can appear only once in a route.")
        if self.fallback_model_ids and not self.primary_model_id:
            raise ValueError("Choose a primary model before adding fallbacks.")
        return self


def _provider_guard(new: AIProviders, prev: AIProviders) -> None:
    if any(p.type == "fake" for p in new.items):
        from ..settings import get_settings

        if get_settings().env == "production":
            raise GuardrailError("The fake provider cannot be configured in production.")


register(
    SettingDef(
        key="ai.providers",
        model=AIProviders,
        default=AIProviders(),
        description="AI providers and their credentials (write-only). Add a row to add a provider.",
        guard=_provider_guard,
        high_risk=True,
        owner_role="AI_OPS",
        tags=("ai",),
    )
)
register(
    SettingDef(
        key="ai.models",
        model=AIModels,
        default=AIModels(),
        description="Model catalogue: capabilities and prices (prices drive FinOps cost reports).",
        owner_role="AI_OPS",
        tags=("ai",),
    )
)
for _task, _needs in AI_TASKS.items():
    register(
        SettingDef(
            key=f"ai.route.{_task}",
            model=AIRoute,
            # Writing tools produce longer answers than a code fix, so they start with more room.
            default=AIRoute(max_tokens=4096, timeout_seconds=120)
            if _task.startswith("tool_")
            else AIRoute(),
            description=f"Primary model and fallback chain for '{_task}' (needs: {', '.join(_needs)}).",
            scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
            owner_role="AI_OPS",
            tags=("ai", "routing"),
        )
    )


class AIDefaults(BaseModel):
    """The platform's default model for each kind of work. A task with no model of its own (`ai.route.<task>`) uses the default
    for its kind: text work goes to `text`, work that needs to see pictures goes to `image`. Setting two defaults therefore
    switches on every task of those kinds, and a task can still be given its own model."""

    text: str | None = Field(None, description="Model id for tasks that need text")
    image: str | None = Field(None, description="Model id for tasks that need to see pictures")


register(
    SettingDef(
        key="ai.defaults",
        model=AIDefaults,
        default=AIDefaults(),
        description="Default model for text work and for picture work. Used by every task that has no model of its own.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        owner_role="AI_OPS",
        tags=("ai", "routing"),
    )
)


# --- Enterprise bring-your-own-key (BYOK) -------------------------------------------------------
# An Enterprise organisation admin may use their own AI accounts. Because a tenant is NOT trusted
# the way a platform admin is, this setting is restricted: only provider types with a fixed or
# allow-listed host (so a tenant cannot make our servers call arbitrary URLs: SSRF), only known
# options, and a hard cap on size. The same guard applies whoever writes it.

BYOK_TYPES = ("openai", "azure_openai", "deepseek", "anthropic", "openai_compatible")
AZURE_HOSTS = (".openai.azure.com", ".cognitiveservices.azure.com", ".services.ai.azure.com")
ADAPTER_OPTIONS = ("api_version", "token_param", "omit_temperature", "api_style")
API_STYLES = ("chat", "responses")
# The kinds of input an organisation can give its own model for (plan 3.22). Text and image serve features today; audio and
# video are saved and tested now and used from Phase 4.
SLOT_KINDS = ("text", "image", "audio", "video")
# Providers built from a slot get ids that start with this, so they can never collide with a hand-made provider.
SLOT_PREFIX = "own-"


def normalise_endpoint(ptype: str, url: str | None) -> tuple[str | None, dict[str, str]]:
    """Accept the address the way a provider shows it, and work out the rest. A person can paste the full URL from their
    provider's page, such as https://x.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview. We keep
    only the address we need and the two facts the path and query carry: which API it speaks (`api_style`: chat or responses)
    and, for Azure, its `api_version`. No network here. Returns (address, detected options)."""
    if not url or not url.strip():
        return url, {}
    raw = url.strip()
    u = urlparse(raw)
    if not u.scheme or not u.netloc:
        return raw, {}
    found: dict[str, str] = {}
    version = parse_qs(u.query).get("api-version")
    if version:
        found["api_version"] = version[0][:40]
    path = u.path.rstrip("/")
    for tail, style in (("/chat/completions", "chat"), ("/responses", "responses")):
        if path.endswith(tail):
            path, found["api_style"] = path[: -len(tail)], style
            break
    if ptype == "azure_openai":
        i = path.find(
            "/openai"
        )  # Azure's own paths (/openai/responses, /openai/deployments/<name>/...) are not part of the address
        if i != -1:
            path = path[:i]
    return f"{u.scheme}://{u.netloc}{path}", found


def check_own_endpoint(ptype: str, base_url: str | None) -> None:
    """Rules for the address a tenant gives for a provider. Raises ValueError with a message for the person.
    (This is the static part; the address is also resolved and checked for private targets when it is saved and before
    every call.)"""
    if ptype == "azure_openai":
        u = urlparse(base_url or "")
        host = (u.hostname or "").lower()
        if (
            u.scheme != "https"
            or u.username
            or u.password
            or u.port not in (None, 443)
            or not host.endswith(AZURE_HOSTS)
            or u.path not in ("", "/")
        ):
            raise ValueError(
                "Azure OpenAI needs your resource address, like https://your-resource.openai.azure.com"
            )
        return
    if ptype not in ("openai_compatible", "anthropic"):
        if base_url:
            raise ValueError(f"{ptype} uses a fixed address; leave the base URL empty.")
        return
    if not base_url:
        if ptype == "openai_compatible":
            raise ValueError(
                "Enter the address of your endpoint, like https://models.example.com/v1"
            )
        return
    from ..ssrf import BlockedTarget, customer_endpoint  # noqa: PLC0415

    u = urlparse(base_url)
    if u.query or u.fragment or u.params or len(u.path) > 200:
        raise ValueError("The address must be a plain web address, without a query or fragment.")
    try:
        _, host, _ = customer_endpoint(base_url)
    except BlockedTarget as e:
        raise ValueError(e.message) from None
    if "." not in host and host != "localhost":
        raise ValueError("Use a full public host name, like models.example.com.")


class OwnModel(BaseModel):
    """One model of the organisation's own, with the kinds of input it handles. The provider, address, key and model name are
    entered once, and the model ticks every kind it can do (a model that reads text and pictures ticks both), so nothing is
    typed twice. Cost and context size are not asked, because the organisation pays its own provider."""

    id: str = Field(
        pattern=r"^[a-z0-9][a-z0-9-]{0,30}$", description="Short name used in settings and usage."
    )
    name: str = Field("", max_length=80, description="What people call it.")
    provider_type: Literal[BYOK_TYPES]  # type: ignore[valid-type]
    base_url: str | None = Field(None, max_length=300)
    api_key: Secret = Field(default_factory=Secret)
    model_name: str = Field(min_length=1, max_length=200)
    options: dict[str, str] = Field(default_factory=dict)
    kinds: list[Literal[SLOT_KINDS]] = Field(  # type: ignore[valid-type]
        min_length=1, max_length=4, description="The kinds of input this model handles."
    )
    enabled: bool = True

    @model_validator(mode="after")
    def _endpoint(self):
        if len(set(self.kinds)) != len(self.kinds):
            raise ValueError("A kind can be ticked only once.")
        base, found = normalise_endpoint(self.provider_type, self.base_url)
        self.base_url = base
        self.options = {
            **found,
            **self.options,
        }  # what the person set wins over what we read from the address
        bad = set(self.options) - set(ADAPTER_OPTIONS)
        if bad:
            raise ValueError(f"Unknown option(s): {', '.join(sorted(bad))}.")
        if self.options.get("api_style", "chat") not in API_STYLES:
            raise ValueError("The API style must be chat or responses.")
        check_own_endpoint(self.provider_type, self.base_url)
        return self


class OwnDefaults(BaseModel):
    """Which of the organisation's models is used first for each kind of input. A kind with one model needs no choice."""

    text: str | None = None
    image: str | None = None
    audio: str | None = None
    video: str | None = None


def effective_defaults(models: list[OwnModel], chosen: OwnDefaults) -> dict[str, str | None]:
    """The model used first for each kind: the one chosen, if it still exists, is on and handles that kind; otherwise the first
    enabled model that handles it; otherwise none."""
    by_id = {m.id: m for m in models}
    out: dict[str, str | None] = {}
    for kind in SLOT_KINDS:
        pick = by_id.get(getattr(chosen, kind) or "")
        if pick is None or not pick.enabled or kind not in pick.kinds:
            pick = next((m for m in models if m.enabled and kind in m.kinds), None)
        out[kind] = pick.id if pick else None
    return out


def _legacy_slots(data: dict) -> dict:
    """Settings saved by the first version of the page held one entry per kind ("slots"), some pointing at another kind's model.
    Turn them into the model list so nothing an organisation entered is lost."""
    slots = data.get("slots") or []
    models: dict[str, dict] = {}
    for sl in slots:
        if isinstance(sl, dict) and not sl.get("same_as") and sl.get("id"):
            m = {k: v for k, v in sl.items() if k not in ("id", "same_as")}
            m |= {
                "id": sl["id"],
                "name": f"{str(sl['id']).capitalize()} model",
                "kinds": [sl["id"]],
            }
            models[sl["id"]] = m
    defaults: dict[str, str] = {}
    for sl in slots:
        if not isinstance(sl, dict) or not sl.get("id"):
            continue
        src = sl.get("id") if not sl.get("same_as") else sl.get("same_as")
        if src in models:
            if sl.get("same_as") and sl["id"] not in models[src]["kinds"]:
                models[src]["kinds"].append(sl["id"])
            defaults[sl["id"]] = src
    out = {k: v for k, v in data.items() if k != "slots"}
    out["own_models"] = [*(out.get("own_models") or []), *models.values()]
    out["defaults"] = {**(out.get("defaults") or {}), **defaults}
    return out


class ByokConfig(BaseModel):
    enabled: bool = Field(False, description="Use this organisation's own AI accounts.")
    own_models: list[OwnModel] = Field(
        default_factory=list,
        max_length=10,
        description="Your models. Tick the kinds of input each one handles.",
    )
    defaults: OwnDefaults = Field(
        default_factory=OwnDefaults, description="The model used first for each kind of input."
    )
    own_models_only: bool = Field(
        False,
        description="Never use the platform's AI. If your own model cannot do the work, the AI step is skipped with a message.",
    )
    providers: list[AIProvider] = Field(default_factory=list, max_length=3)
    models: list[AIModel] = Field(default_factory=list, max_length=10)
    model_order: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="Model ids to try, in order. Models that cannot do a task are skipped for it.",
    )
    only_tasks: list[Literal[tuple(AI_TASKS)]] = Field(  # type: ignore[valid-type]
        default_factory=list,
        description="Use your own accounts only for these tasks. Empty = all tasks.",
    )
    fallback_to_platform: bool = Field(
        False,
        description="If your accounts fail, fall back to the platform's AI (counts toward platform usage).",
    )

    @model_validator(mode="before")
    @classmethod
    def _migrate(cls, data):
        return _legacy_slots(data) if isinstance(data, dict) and "slots" in data else data

    @model_validator(mode="after")
    def _check(self):
        pids = [p.id for p in self.providers]
        mids = [m.id for m in self.models]
        if len(pids) != len(set(pids)) or len(mids) != len(set(mids)):
            raise ValueError("Provider and model ids must be unique.")
        for p in self.providers:
            if p.type not in BYOK_TYPES:
                raise ValueError(
                    f"Provider type {p.type} is not available for your own accounts. Use one of: {', '.join(BYOK_TYPES)}."
                )
            if p.id.startswith(SLOT_PREFIX):
                raise ValueError(f"Provider ids cannot start with {SLOT_PREFIX!r}.")
            p.base_url, found = normalise_endpoint(p.type, p.base_url)
            p.options = {**found, **p.options}
            check_own_endpoint(p.type, p.base_url)
            bad = set(p.options) - set(ADAPTER_OPTIONS)
            if bad:
                raise ValueError(f"Unknown option(s): {', '.join(sorted(bad))}.")
        for m in self.models:
            if m.provider_id not in pids:
                raise ValueError(f"Model {m.id} refers to a provider that is not in your list.")
        if any(x not in mids for x in self.model_order):
            raise ValueError("model_order names a model that is not in your list.")
        ids = [m.id for m in self.own_models]
        if len(ids) != len(set(ids)):
            raise ValueError("Your models must have different names.")
        for kind in SLOT_KINDS:
            chosen = getattr(self.defaults, kind)
            if chosen is None:
                continue
            m = next((x for x in self.own_models if x.id == chosen), None)
            if m is None or kind not in m.kinds:
                raise ValueError(
                    f"The default {kind} model must be one of your models that handles {kind}."
                )
        if self.enabled and not self.model_order and not any(m.enabled for m in self.own_models):
            raise ValueError("Add at least one model before enabling.")
        if self.own_models_only and not self.enabled:
            raise ValueError("Switch on your own models before choosing to use only them.")
        return self


register(
    SettingDef(
        key="ai.byok",
        model=ByokConfig,
        default=ByokConfig(),
        description="An organisation's own AI provider accounts (Enterprise). Keys are write-only.",
        scopes=frozenset({Scope.ORG}),
        owner_role="ORG_ADMIN",
        tags=("ai", "byok"),
    )
)


class SecurityKill(BaseModel):
    """Platform switches, per organisation, for the Enterprise security features. Only a platform administrator can set them
    (the organisation's own pages never write this setting). Used when a connection is abusing something or must be stopped."""

    storage: bool = Field(
        False, description="Stop reading and writing this organisation's own storage."
    )
    models: bool = Field(False, description="Stop using this organisation's own AI models.")
    reason: str = Field("", max_length=300)


register(
    SettingDef(
        key="security.kill",
        model=SecurityKill,
        default=SecurityKill(),
        description="Per-organisation switches that stop its own storage or own AI models.",
        scopes=frozenset({Scope.ORG}),
        high_risk=True,
        tags=("security",),
    )
)


# --- Web scanner ----------------------------------------------------------------------------------


class ScanEngines(BaseModel):
    axe: bool = Field(True, description="axe-core")
    ibm: bool = Field(True, description="IBM Equal Access")
    htmlcs: bool = Field(True, description="HTML_CodeSniffer")
    page_timeout_seconds: int = Field(45, ge=5, le=180, description="Per page: load and analysis")
    max_pages_cap: int = Field(
        100,
        ge=1,
        le=2000,
        description="Platform ceiling on pages per scan, whatever the plan allows",
    )
    politeness_delay_ms: int = Field(
        250, ge=0, le=5000, description="Pause between pages of a crawl"
    )
    respect_robots: bool = Field(True, description="Honour robots.txt when crawling")
    unverified_crawl_pages: int = Field(
        5,
        ge=1,
        le=50,
        description="Largest crawl allowed on a site the organisation has not verified",
    )
    max_concurrent_per_org: int = Field(
        2, ge=1, le=20, description="Scans one organisation can run at once"
    )
    creations_per_minute: int = Field(
        10, ge=1, le=600, description="Scan requests per organisation per minute"
    )
    screenshots: bool = Field(True, description="Save a screenshot of each scanned page")
    screenshot_pages: int = Field(
        25, ge=0, le=200, description="Most pages per scan that keep a screenshot"
    )
    screenshot_max_height: int = Field(
        5000, ge=800, le=12000, description="Tallest part of a page to save, in pixels"
    )
    screenshot_quality: int = Field(60, ge=30, le=90, description="JPEG quality (higher = bigger)")
    screen_reader: bool = Field(
        True,
        description="Record what a virtual screen reader says on each page and check it (ADR 0037)",
    )
    screen_reader_pages: int = Field(
        25, ge=0, le=500, description="Most pages per scan that get a screen reader reading"
    )

    @model_validator(mode="after")
    def _one_engine(self):
        if not (self.axe or self.ibm or self.htmlcs):
            raise ValueError("At least one scan engine must stay enabled.")
        return self

    def enabled(self) -> tuple[str, ...]:
        return tuple(e for e in ("axe", "ibm", "htmlcs") if getattr(self, e))


register(
    SettingDef(
        key="scan.engines",
        model=ScanEngines,
        default=ScanEngines(),
        description="Which engines run, timeouts, crawl limits and rate limits. Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("scan",),
    )
)


class DiscoveryLimits(BaseModel):
    """Page discovery for projects (ADR 0031): a cheap crawl that finds pages without running any accessibility engine."""

    enabled: bool = Field(True, description="Allow page discovery")
    unverified_pages: int = Field(
        50,
        ge=1,
        le=500,
        description="Most pages that can be indexed on a site the organisation has not verified",
    )
    max_pages_cap: int = Field(
        10000, ge=1, le=100000, description="Platform ceiling on pages indexed in one project"
    )
    max_depth_cap: int = Field(
        10, ge=1, le=20, description="Platform ceiling on how deep links are followed"
    )
    politeness_delay_ms: int = Field(
        250, ge=0, le=5000, description="Smallest gap between the starts of two requests to a site"
    )
    request_timeout_seconds: int = Field(15, ge=2, le=60, description="Per request")
    max_page_kb: int = Field(2048, ge=64, le=16384, description="Most of a page that is read")
    max_sitemaps: int = Field(20, ge=1, le=200, description="Most sitemap files read in one run")
    runs_per_hour: int = Field(
        6, ge=1, le=600, description="Discovery runs one organisation can start per hour"
    )
    cooldown_minutes: int = Field(
        2, ge=0, le=1440, description="Wait between the start of two runs for the same project"
    )
    max_concurrent_per_org: int = Field(
        1, ge=1, le=20, description="Runs one organisation can have at once"
    )


register(
    SettingDef(
        key="discovery.limits",
        model=DiscoveryLimits,
        default=DiscoveryLimits(),
        description="Page discovery: ceilings, politeness and rate limits. Pages indexed per project and projects per organisation are plan limits (pages_per_project, projects_max). Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("scan", "projects"),
    )
)


class ScheduleLimits(BaseModel):
    """Scheduled re-audits of chosen pages in a project (ADR 0034)."""

    enabled: bool = Field(True, description="Allow scheduled audits")
    max_per_project: int = Field(5, ge=1, le=50, description="Schedules one project can have")
    max_runs_per_sweep: int = Field(
        50, ge=1, le=500, description="Most schedules started in one pass of the scheduler"
    )


register(
    SettingDef(
        key="projects.schedules",
        model=ScheduleLimits,
        default=ScheduleLimits(),
        description="Scheduled audits of a project's chosen pages: on or off, and how many a project can have. Each run costs credits like any audit. Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("scan", "projects"),
    )
)


class CodeFixPolicy(BaseModel):
    enabled: bool = Field(True, description="Offer code-fix suggestions on findings")
    per_minute: int = Field(
        20, ge=1, le=600, description="Fix requests per organisation per minute"
    )
    escalate: bool = Field(
        True,
        description="If the light model cannot produce a valid fix, try the stronger `code_fix_escalate` route once",
    )
    validation: Literal["off", "sample", "always"] = Field(
        "sample",
        description="Independent review of model-written fixes by the `code_fix_validate` route. "
        "Always = a fix is not shown unless the reviewer approves it.",
    )
    validation_sample_rate: float = Field(
        0.1, ge=0, le=1, description="Share of fixes reviewed when validation is 'sample'"
    )
    use_ai: bool = Field(
        True,
        description="Let a model propose fixes when no ready-made recipe applies. Off = recipes only; "
        "the element's HTML tag is sent to the AI provider when on.",
    )


register(
    SettingDef(
        key="ai.code_fix",
        model=CodeFixPolicy,
        default=CodeFixPolicy(),
        description="Code-fix suggestions: on or off, request rate, and whether a model may be used.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        owner_role="AI_OPS",
        tags=("ai",),
    )
)


class ApiLimits(BaseModel):
    requests_per_minute: int = Field(
        120, ge=1, le=6000, description="Requests per API key per minute"
    )
    max_keys_per_org: int = Field(10, ge=1, le=200, description="Active API keys per organisation")
    max_key_lifetime_days: int | None = Field(
        None, ge=1, le=3650, description="Longest a key may live; empty = keys can be non-expiring"
    )


register(
    SettingDef(
        key="api.limits",
        model=ApiLimits,
        default=ApiLimits(),
        description="Public API: request rate per key, keys per organisation, and key lifetime.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("api",),
    )
)


# --- Two-step verification policy ------------------------------------------------------------------------


def _mfa_default(attr: str):
    """Starting value comes from the environment (so development can start with MFA off); admins override it in /admin."""

    def make() -> str:
        from ..settings import get_settings

        return getattr(get_settings(), attr)

    return make


class MfaPolicy(BaseModel):
    """Who must use two-step verification at sign-in. Change it in /admin -> Settings -> auth.mfa.

    required  everyone in the group must enrol and enter a code at every sign-in
    optional  only people who have enrolled are asked for a code
    off       nobody is asked, even if enrolled. DEVELOPMENT ONLY: refused for platform administrators when
              ENV=production (and a banner shows in /admin while it is off)."""

    super_admin: Literal["required", "optional", "off"] = Field(
        default_factory=_mfa_default("mfa_super_admin_default"),
        description="Platform administrators (the /admin console)",
    )
    org_admin: Literal["required", "optional", "off"] = Field(
        default_factory=_mfa_default("mfa_org_admin_default"),
        description="Organisation administrators",
    )
    issuer: str = Field(
        "a11y", min_length=1, max_length=40, description="Name shown in authenticator apps"
    )


def _mfa_guard(new: MfaPolicy, prev: MfaPolicy) -> None:
    from ..settings import get_settings

    if get_settings().env == "production" and new.super_admin == "off":
        raise GuardrailError(
            "Two-step verification cannot be switched off for platform administrators in production."
        )


register(
    SettingDef(
        key="auth.mfa",
        model=MfaPolicy,
        default=MfaPolicy(),
        description="Two-step verification policy for administrators. 'off' is for development only.",
        guard=_mfa_guard,
        high_risk=True,
        tags=("auth", "security"),
    )
)


# --- Documents and eBooks (PROJECT_PLAN Phase 3; ADR 0020) --------------------------------------------------
# Everything about customer-file handling is an admin setting, so limits can be tightened or relaxed per plan or
# per organisation without a deploy. The safety knobs are global-only and high-risk.


class DocumentUploads(BaseModel):
    enabled: bool = Field(True, description="Accept document uploads at all (a kill switch)")
    allow_pdf: bool = Field(True, description="Accept PDF files")
    allow_docx: bool = Field(True, description="Accept Word (.docx) files")
    allow_pptx: bool = Field(True, description="Accept PowerPoint (.pptx) files")
    allow_epub: bool = Field(True, description="Accept EPUB files")
    max_mb_pdf: int = Field(50, ge=1, le=500, description="Largest PDF, in megabytes")
    max_mb_docx: int = Field(25, ge=1, le=500, description="Largest Word file, in megabytes")
    max_mb_pptx: int = Field(50, ge=1, le=500, description="Largest PowerPoint file, in megabytes")
    max_mb_epub: int = Field(50, ge=1, le=500, description="Largest EPUB, in megabytes")
    max_pages: int = Field(
        500,
        ge=1,
        le=10000,
        description="Most pages (or slides) in one file; a longer file is refused",
    )
    max_files_per_hour: int = Field(
        60, ge=1, le=10000, description="Uploads one organisation may make per hour"
    )
    max_active_files: int = Field(
        500, ge=1, le=1000000, description="Files one organisation may keep at once"
    )

    def kinds(self) -> tuple[str, ...]:
        return tuple(k for k in ("pdf", "docx", "pptx", "epub") if getattr(self, f"allow_{k}"))

    def max_bytes(self, kind: str) -> int:
        return int(getattr(self, f"max_mb_{kind}")) * 1024 * 1024


register(
    SettingDef(
        key="documents.uploads",
        model=DocumentUploads,
        default=DocumentUploads(),
        description="Which document types are accepted, size and page limits, and upload rates. Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("documents",),
    )
)


class DocumentSafety(BaseModel):
    """How untrusted files are checked before anything reads them. Platform-wide on purpose: a customer or plan
    must not be able to weaken it."""

    malware_scan: Literal["required", "off"] = Field(
        "required",
        description="'required': a file is held back until the virus scanner has passed it, and stays held if the "
        "scanner is down. 'off' is for development only and is refused in production.",
    )
    scan_timeout_seconds: int = Field(
        60, ge=5, le=600, description="How long the virus scanner may take on one file"
    )
    reject_encrypted: bool = Field(
        True, description="Refuse password-protected files (they cannot be audited)"
    )
    reject_active_content: bool = Field(
        True,
        description="Refuse PDFs that carry scripts or launch actions. Turn off only if customers need to audit "
        "interactive forms; the file is still virus-scanned.",
    )
    zip_max_entries: int = Field(
        5000, ge=10, le=100000, description="Most items inside a Word, PowerPoint or EPUB file"
    )
    zip_max_uncompressed_mb: int = Field(
        500, ge=1, le=5000, description="Most data a Word, PowerPoint or EPUB file may expand to"
    )
    zip_max_ratio: int = Field(
        200,
        ge=2,
        le=10000,
        description="Largest allowed expansion of any one item (a 'zip bomb' guard)",
    )
    max_attempts: int = Field(
        5, ge=1, le=20, description="How often a check is retried when the scanner is unavailable"
    )


def _safety_guard(new: DocumentSafety, prev: DocumentSafety) -> None:
    from ..settings import get_settings

    if get_settings().env == "production" and new.malware_scan == "off":
        raise GuardrailError("The virus scan cannot be switched off in production.")


register(
    SettingDef(
        key="documents.safety",
        model=DocumentSafety,
        default=DocumentSafety(),
        description="Virus scan, encrypted and active-content policy, and zip-bomb limits for uploaded files.",
        guard=_safety_guard,
        high_risk=True,
        tags=("documents", "security"),
    )
)


class DocumentRetention(BaseModel):
    retention_days: int = Field(
        30, ge=1, le=3650, description="Days a customer's files are kept before they are deleted"
    )
    rejected_retention_days: int = Field(
        3,
        ge=1,
        le=90,
        description="Days a refused or infected file is kept (for support) before deletion",
    )
    purge_batch: int = Field(200, ge=1, le=5000, description="Most files deleted per hourly sweep")


register(
    SettingDef(
        key="documents.retention",
        model=DocumentRetention,
        default=DocumentRetention(),
        description="How long customer files are kept. Set shorter for a plan or organisation with stricter needs.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("documents", "privacy"),
    )
)


class DocumentReviewPolicy(BaseModel):
    """Human review of documents (ADR 0023): a customer asks a person on our team to check, and if possible fix, a PDF."""

    enabled: bool = Field(True, description="Customers can ask a person to check a document")
    sla_hours: int = Field(
        48, ge=1, le=720, description="Hours within which a requested review should be finished"
    )
    claim_timeout_hours: int = Field(
        8,
        ge=1,
        le=72,
        description="A reviewer who has held a file this long without finishing loses it, and it returns to the queue",
    )
    max_open_per_org: int = Field(
        5,
        ge=1,
        le=100,
        description="Reviews one organisation may have waiting or in progress at once",
    )
    reviewer_cost_per_hour: int = Field(
        0,
        ge=0,
        le=1_000_000,
        description="What an hour of reviewer time costs, in rupees. Used only to report the cost of a review and of a page.",
    )


register(
    SettingDef(
        key="documents.review",
        model=DocumentReviewPolicy,
        default=DocumentReviewPolicy(),
        description="Human review of documents: on or off, turnaround target, queue limits and the cost of reviewer time. Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("documents",),
    )
)


# --- Data policy (PROJECT_PLAN Phase 3; ADR 0024) ---------------------------------------------------------------------
# Three layers. The platform decides which REGIONS exist (data.regions). The platform decides, per plan or organisation,
# which CONTROLS an organisation may use (data.controls). The organisation then sets its own POLICY inside those limits
# (data.policy, edited by its administrator on /org/data-policy). The strictest answer always wins.


class StorageRegion(BaseModel):
    id: str = Field(
        pattern=r"^[a-z0-9][a-z0-9-]{0,29}$", description="Short name, for example eu or in"
    )
    label: str = Field(
        max_length=80, description="What customers see, for example 'European Union (Frankfurt)'"
    )
    bucket: str | None = Field(
        None, max_length=100, description="Storage bucket; empty = the platform's default bucket"
    )
    aws_region: str | None = Field(
        None, max_length=40, description="The storage provider's own region name"
    )
    endpoint_url: str | None = Field(
        None, max_length=300, description="Only for S3-compatible stores that are not AWS"
    )
    is_active: bool = Field(
        True,
        description="Offered for new files. Switch off instead of deleting a region that holds files",
    )


class StorageRegions(BaseModel):
    items: list[StorageRegion] = Field(default_factory=list)
    default_id: str = Field(
        "default",
        max_length=30,
        description="Where files go unless the organisation chooses otherwise",
    )

    @model_validator(mode="after")
    def _check(self):
        ids = [r.id for r in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Region ids must be unique.")
        if self.default_id != "default" and self.default_id not in ids:
            raise ValueError("The default region must be one of the regions listed.")
        for r in self.items:
            if r.id == self.default_id and not r.is_active:
                raise ValueError("The default region cannot be switched off.")
        return self


register(
    SettingDef(
        key="data.regions",
        model=StorageRegions,
        default=StorageRegions(),
        description="Where customer files can be stored. The built-in region 'default' always exists and uses the platform's storage settings. "
        "Files stay in the region they were uploaded to: never remove a region that holds files, switch it off instead.",
        scopes=frozenset({Scope.GLOBAL}),
        high_risk=True,
        tags=("documents", "privacy"),
    )
)


class DataControls(BaseModel):
    """What an organisation's administrator is allowed to decide for themselves. Set it for everyone, one plan or one organisation."""

    can_choose_region: bool = Field(
        False, description="May choose where new files are stored (from the active regions)"
    )
    can_enable_ai: bool = Field(
        False, description="May allow AI models to process their documents (off by default)"
    )
    can_set_retention: bool = Field(
        True, description="May keep files for a shorter time than the plan's default"
    )
    can_block_human_review: bool = Field(
        True, description="May forbid people on our team from opening their files"
    )
    min_retention_days: int = Field(
        1, ge=1, le=3650, description="The shortest time an organisation may choose to keep files"
    )


register(
    SettingDef(
        key="data.controls",
        model=DataControls,
        default=DataControls(),
        description="Which privacy controls an organisation may use: region, AI on documents, shorter retention, blocking human review.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("documents", "privacy"),
    )
)


class OrgDataPolicy(BaseModel):
    """An organisation's own choices. Anything the platform has not allowed it to change is ignored, and the page says so."""

    retention_days: int | None = Field(
        None,
        ge=1,
        le=3650,
        description="Keep files this many days (never longer than the plan allows)",
    )
    storage_region: str | None = Field(
        None, max_length=30, description="Where new files are stored"
    )
    allow_human_review: bool = Field(
        True, description="People on our team may open files you ask them to check"
    )
    ai_on_documents: bool = Field(False, description="AI models may process your documents")
    ai_require_zero_retention: bool = Field(
        True, description="Only use AI providers that do not keep or train on what they receive"
    )
    ai_regions: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Only use AI providers that process in these regions; empty = any",
    )

    @model_validator(mode="after")
    def _clean(self):
        self.ai_regions = sorted({r.strip().lower() for r in self.ai_regions if r.strip()})
        return self


register(
    SettingDef(
        key="data.policy",
        model=OrgDataPolicy,
        default=OrgDataPolicy(),
        description="An organisation's own data choices (retention, region, human review, AI on documents). Normally edited by the organisation's administrator on /org/data-policy.",
        scopes=frozenset({Scope.ORG}),
        tags=("documents", "privacy"),
    )
)


class OfficeChecks(BaseModel):
    """How strict the Word and PowerPoint checks are (ADR 0025). They find patterns; these numbers say how many make a finding."""

    min_font_size_pt: int = Field(
        12,
        ge=6,
        le=36,
        description="Slide text smaller than this many points is reported (PowerPoint)",
    )
    long_document_words: int = Field(
        250,
        ge=50,
        le=5000,
        description="A Word document with more words than this and no headings is reported",
    )
    fake_list_min_lines: int = Field(
        3,
        ge=2,
        le=20,
        description="This many lines in a row that start with a typed bullet or number are reported as a hand-made list",
    )
    empty_paragraph_run: int = Field(
        3,
        ge=2,
        le=20,
        description="This many empty lines in a row are reported as spacing made with the Enter key",
    )
    words_per_page: int = Field(
        400,
        ge=100,
        le=2000,
        description="Used to estimate a Word document's pages (and so its quota use) from its text",
    )


class DocumentAIFix(BaseModel):
    """AI drafts for the guided fix (ADR 0026). A person always reviews the drafts before anything is built."""

    enabled: bool = Field(
        True,
        description="Offer 'Suggest fixes with AI' on the fix page (still subject to the organisation's data policy)",
    )
    max_images: int = Field(
        200,
        ge=0,
        le=1000,
        description="Most images described in one run (the rest are listed as skipped; run again for them)",
    )
    max_image_mb: int = Field(
        4, ge=1, le=20, description="An image larger than this is not sent to a model"
    )
    max_text_chars: int = Field(
        4000,
        ge=500,
        le=20000,
        description="Most characters of document text sent to a model per request",
    )
    alt_max_chars: int = Field(
        250, ge=60, le=1000, description="Longest alternative text a draft may have"
    )
    use_vision: bool = Field(
        True,
        description="Describe an image by looking at it, when a model that can see is set up for 'alt_text'. Otherwise the words around it are used",
    )


register(
    SettingDef(
        key="documents.ai_fix",
        model=DocumentAIFix,
        default=DocumentAIFix(),
        description="Limits for AI-drafted fixes to documents. Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("documents", "ai"),
    )
)


register(
    SettingDef(
        key="documents.office_checks",
        model=OfficeChecks,
        default=OfficeChecks(),
        description="Thresholds for the Word and PowerPoint accessibility checks. Override per plan or organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.PLAN, Scope.ORG}),
        tags=("documents",),
    )
)
