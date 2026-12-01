"""The AI tools hub (plan 3.23, ADR 0028): generate text, translate, edit, assessments, standards alignment, prompt help and
alternative text, run on the same AI gateway as everything else.

* **Which plan gets which tool is a setting** (`tools.catalog`, global with per-organisation overrides), edited in /admin. A tool the
  plan does not include is shown, switched off, with the reason, never hidden.
* **Every tool is one AI task** (`tool_text`, `tool_translate` ...), so an administrator gives each its own model, an Enterprise
  organisation's own models serve it automatically, and "own models only" is respected.
* **Output is checked, not trusted.** Tools that return structure (assessments, standards, prompts) must return valid JSON that
  passes our checks; one repair attempt is made, then the run fails and is not counted. Standards codes are accepted only if they
  are in the administrator's catalogue; without a catalogue every code is marked as unverified.
* **A run is kept for the organisation's retention period** (what people made, and what monthly limits are counted from). Failed
  runs are never counted against a limit."""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select, text

from . import data_policy, flags
from .ai import AIUnavailable, LLMRequest, Message, get_gateway
from .ai.gateway import effective_primary
from .celery_app import celery_app
from .config import get_config
from .config.registry import Scope, SettingDef, register
from .db import admin_session, dispose_engines, tenant_session
from .models import ToolRun

log = logging.getLogger(__name__)
ALL_PLANS = ("TRIAL", "STARTER", "GROWTH", "ENTERPRISE")
MAX_RUNS_PER_MINUTE = 30


# --- the catalogue (code: a tool must exist to be offered) -----------------------------------------------------------


@dataclass(frozen=True)
class Tool:
    id: str
    label: str
    blurb: str
    group: Literal["write", "learn", "media", "accessibility"]
    task: str | None  # the AI task that serves it (an administrator routes it to a model)
    built: bool  # False: shown as "coming soon", cannot be run yet
    default_plans: tuple[str, ...]
    default_limit: int | None = (
        200  # per month, for every plan except Enterprise (unlimited by default)
    )


TOOLS: dict[str, Tool] = {
    t.id: t
    for t in [
        Tool(
            "assessments",
            "Quiz Builder",
            "Quiz questions with answers and explanations from your own material.",
            "learn",
            "tool_assessment",
            True,
            ("ENTERPRISE",),
        ),
        Tool(
            "images",
            "Image Studio",
            "Pictures from a description.",
            "media",
            None,
            False,
            ("ENTERPRISE",),
        ),
        Tool(
            "text",
            "Writing Studio",
            "Drafts, summaries, emails and lessons in the tone and length you choose.",
            "write",
            "tool_text",
            True,
            ("GROWTH", "ENTERPRISE"),
        ),
        Tool(
            "translations",
            "Translator",
            "Translate text into another language and keep its meaning and layout.",
            "write",
            "tool_translate",
            True,
            ("GROWTH", "ENTERPRISE"),
        ),
        Tool(
            "editing",
            "Clarity Editor",
            "Improve, simplify, shorten, expand or fix text, with a plain-language option.",
            "write",
            "tool_edit",
            True,
            ("GROWTH", "ENTERPRISE"),
        ),
        Tool(
            "standards",
            "Standards Match",
            "Match learning content to the standards it supports.",
            "learn",
            "tool_standards",
            True,
            ("ENTERPRISE",),
        ),
        Tool(
            "video",
            "Video Studio",
            "Short videos from a description.",
            "media",
            None,
            False,
            ("ENTERPRISE",),
        ),
        Tool(
            "accessibility",
            "Access Check",
            "Check a website or a document, fix what is found, and write alternative text for a picture.",
            "accessibility",
            "alt_text",
            True,
            ("TRIAL", "STARTER", "GROWTH", "ENTERPRISE"),
            None,
        ),
        Tool(
            "audio",
            "Voice Studio",
            "Spoken audio from text.",
            "media",
            None,
            False,
            ("ENTERPRISE",),
        ),
        Tool(
            "promptly",
            "Prompt Coach",
            "Turn a rough idea into a clear, reusable prompt, or improve one you already have.",
            "write",
            "tool_prompt",
            True,
            ("GROWTH", "ENTERPRISE"),
        ),
    ]
}
HUB_ORDER = (
    "assessments", "images", "text", "translations", "editing",
    "standards", "video", "accessibility", "audio", "promptly",
)  # fmt: skip


# --- administrator settings -------------------------------------------------------------------------------------------


class PlanLimit(BaseModel):
    id: str = Field(description="Plan id, like GROWTH")
    limit: int = Field(ge=0, le=1_000_000, description="Runs per month on this plan")


class ToolEntry(BaseModel):
    id: Literal[tuple(TOOLS)] = Field(description="The tool")  # type: ignore[valid-type]
    label: str = Field(
        "", max_length=40, description="Name shown to people. Leave empty for the built-in name."
    )
    enabled: bool = Field(True, description="Switch this tool off for everyone")
    plans: list[str] = Field(default_factory=list, description="Plans that may use it")
    limits: list[PlanLimit] = Field(
        default_factory=list, description="Monthly runs per plan. A plan with no row is unlimited."
    )

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.plans)) != len(self.plans):
            raise ValueError("A plan can be listed only once.")
        ids = [x.id for x in self.limits]
        if len(ids) != len(set(ids)):
            raise ValueError("A plan can have only one limit.")
        return self


class ToolsCatalog(BaseModel):
    items: list[ToolEntry] = Field(
        default_factory=list,
        description="Per tool. A tool with no row uses its built-in default (see the AI tools admin tab).",
    )

    @model_validator(mode="after")
    def _unique(self):
        ids = [i.id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each tool can appear only once.")
        return self


register(
    SettingDef(
        key="tools.catalog",
        model=ToolsCatalog,
        default=ToolsCatalog(),
        description="Which plans may use each AI tool, and their monthly limits. Set it for everyone, or for one organisation.",
        scopes=frozenset({Scope.GLOBAL, Scope.ORG}),
        owner_role="PLATFORM_OWNER",
        tags=("ai", "tools"),
    )
)


class Standard(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    title: str = Field(max_length=300)


class Framework(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    label: str = Field(max_length=100)
    description: str = Field("", max_length=300)
    items: list[Standard] = Field(
        default_factory=list,
        max_length=5000,
        description="The standards of this framework. With a list, matches are checked against it. Without one, every code is "
        "marked as unverified.",
    )


class StandardsConfig(BaseModel):
    frameworks: list[Framework] = Field(
        default_factory=lambda: [
            Framework(id="ccss", label="Common Core State Standards (US)"),
            Framework(id="ngss", label="Next Generation Science Standards (US)"),
            Framework(id="ncert", label="NCERT / CBSE learning outcomes (India)"),
        ],
        max_length=30,
    )

    @model_validator(mode="after")
    def _unique(self):
        ids = [f.id for f in self.frameworks]
        if len(ids) != len(set(ids)):
            raise ValueError("Framework ids must be unique.")
        return self


register(
    SettingDef(
        key="tools.standards",
        model=StandardsConfig,
        default=StandardsConfig(),
        description="Standards frameworks offered by Standards Alignment, with an optional catalogue of codes to check matches against.",
        scopes=frozenset({Scope.GLOBAL, Scope.ORG}),
        owner_role="PLATFORM_OWNER",
        tags=("ai", "tools"),
    )
)


def default_entry(tool_id: str) -> ToolEntry:
    t = TOOLS[tool_id]
    return ToolEntry(
        id=t.id,  # type: ignore[arg-type]
        enabled=True,
        plans=list(t.default_plans),
        limits=[
            PlanLimit(id=p, limit=t.default_limit)
            for p in t.default_plans
            if p != "ENTERPRISE" and t.default_limit is not None
        ],
    )


def label_of(tool_id: str, entry: ToolEntry | None) -> str:
    """The name people see: the administrator's own, or the built-in one."""
    return (entry.label.strip() if entry and entry.label else "") or TOOLS[tool_id].label


def resolve_entries(cfg: ToolsCatalog) -> dict[str, ToolEntry]:
    """Every tool's effective entry: the administrator's row, or the built-in default for a tool that has none."""
    have = {i.id: i for i in cfg.items}
    return {tid: have.get(tid) or default_entry(tid) for tid in TOOLS}


# --- who may use what ---------------------------------------------------------------------------------------------------


class ToolRefused(Exception):
    def __init__(self, http: int, code: str, message: str, **extra) -> None:
        super().__init__(message)
        self.http, self.code, self.message, self.extra = http, code, message, extra


@dataclass(frozen=True)
class Availability:
    ok: bool
    reason: str | None  # None when ok
    message: str
    used: int
    limit: int | None
    configured: bool


async def _month_usage(org_id: uuid.UUID) -> dict[str, int]:
    async with tenant_session(org_id) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT tool, count(*) AS n FROM tool_runs WHERE status = 'READY' "
                    "AND created_at >= date_trunc('month', now()) GROUP BY tool"
                )
            )
        ).all()
    return {r.tool: int(r.n) for r in rows}


async def _configured(org_id: uuid.UUID, plan_id: str, task: str | None) -> bool:
    """Is a model set for this tool's task (the platform's, or the organisation's own)? Shown on the hub so a person is not
    sent to a tool that will only say it is not set up."""
    if task is None:
        return False
    cfg = get_config()
    if await effective_primary(cfg, task, org_id, plan_id):
        return True
    own = (await cfg.effective("ai.byok", org_id=org_id)).value
    return bool(own.enabled and (own.own_models or own.model_order))


async def availability_all(org_id: uuid.UUID, plan_id: str) -> dict[str, Availability]:
    on = await flags.enabled("ai_tools", org_id=org_id, plan_id=plan_id)
    entries = resolve_entries((await get_config().effective("tools.catalog", org_id=org_id)).value)
    used = await _month_usage(org_id)
    out: dict[str, Availability] = {}
    for tid, t in TOOLS.items():
        e = entries[tid]
        limit = next((x.limit for x in e.limits if x.id == plan_id), None)
        n = used.get(tid, 0)
        configured = await _configured(org_id, plan_id, t.task) if t.built else False
        if not on:
            r = ("flag_off", "AI tools are switched off for your account at the moment.")
        elif not t.built:
            r = ("coming_soon", "Coming soon.")
        elif not e.enabled:
            r = ("switched_off", "This tool is switched off at the moment.")
        elif plan_id not in e.plans:
            r = ("not_in_plan", "This tool is not part of your plan.")
        elif limit is not None and n >= limit:
            r = (
                "limit_reached",
                f"You have used all {limit} runs of this tool for this month on your plan.",
            )
        elif tid != "accessibility" and not configured:
            r = (
                "not_configured",
                "This tool is not set up yet. Ask your administrator to choose a model for it.",
            )
        else:
            r = (None, "")
        out[tid] = Availability(r[0] is None, r[0], r[1], n, limit, configured)
    return out


# --- inputs ---------------------------------------------------------------------------------------------------------------

Tone = Literal["neutral", "friendly", "formal", "persuasive", "plain"]
LengthT = Literal["short", "medium", "long"]


class TextIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    tone: Tone = "neutral"
    length: LengthT = "medium"
    audience: str = Field("", max_length=200)
    reading_level: str = Field("", max_length=60)


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    target_language: str = Field(min_length=2, max_length=60)
    source_language: str = Field("", max_length=60)
    keep_formatting: bool = True


class EditIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    action: Literal[
        "improve", "simplify", "plain_language", "shorten", "expand", "fix_grammar", "change_tone"
    ] = "improve"
    instructions: str = Field("", max_length=500)
    reading_level: str = Field("", max_length=60)
    tone: Tone = "neutral"


class PromptlyIn(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    use_for: Literal["general", "text", "image", "audio", "video"] = "general"
    existing_prompt: str = Field("", max_length=4000)


class AssessmentIn(BaseModel):
    source: str = Field(min_length=1, max_length=8000)
    question_types: list[Literal["multiple_choice", "true_false", "short_answer"]] = Field(
        default_factory=lambda: ["multiple_choice"], min_length=1, max_length=3
    )
    count: int = Field(5, ge=1, le=20)
    level: str = Field("", max_length=60)
    difficulty: Literal["easy", "medium", "hard"] = "medium"


class StandardsIn(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    framework: str = Field(min_length=1, max_length=40)
    max_matches: int = Field(5, ge=1, le=10)


class AltTextIn(BaseModel):
    image_base64: str = Field(min_length=20, max_length=6_000_000)
    media_type: Literal["image/png", "image/jpeg", "image/webp", "image/gif"]
    context: str = Field("", max_length=500)


INPUTS: dict[str, type[BaseModel]] = {
    "text": TextIn,
    "translations": TranslateIn,
    "editing": EditIn,
    "promptly": PromptlyIn,
    "assessments": AssessmentIn,
    "standards": StandardsIn,
    "accessibility": AltTextIn,
}

# --- prompts and outputs -----------------------------------------------------------------------------------------------------

PLAIN = (
    "Write clearly in plain language. Do not invent facts, quotations, statistics or sources. "
    "Do not mention that you are an AI. Reply with the result only, with no preface or closing remark."
)


def _clean(s: str) -> str:
    s = s.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", s, re.S)
    return (m.group(1) if m else s).strip()


def _json_from(s: str):
    s = _clean(s)
    try:
        return json.loads(s)
    except ValueError:
        a, b = s.find("{"), s.rfind("}")
        if a != -1 and b > a:
            return json.loads(s[a : b + 1])
        raise


def _build_text(i: TextIn) -> list[Message]:
    spec = {"short": "about 100 words", "medium": "about 300 words", "long": "about 700 words"}[
        i.length
    ]
    extras = [f"Tone: {i.tone}.", f"Length: {spec}."]
    if i.audience:
        extras.append(f"Audience: {i.audience}.")
    if i.reading_level:
        extras.append(f"Reading level: {i.reading_level}.")
    return [
        Message("system", f"You write content for the user. {PLAIN}"),
        Message("user", f"{i.prompt}\n\n" + " ".join(extras)),
    ]


def _build_translate(i: TranslateIn) -> list[Message]:
    src = f" from {i.source_language}" if i.source_language else ""
    keep = (
        "Keep the structure, line breaks, lists, numbers and any markup exactly as they are; translate only the words."
        if i.keep_formatting
        else "Write natural prose."
    )
    return [
        Message(
            "system",
            f"You are a careful translator. Translate{src} into {i.target_language}. {keep} "
            "Keep names, product names and code unchanged. Do not add notes. Reply with the translation only.",
        ),
        Message("user", i.text),
    ]


EDIT_ACTIONS = {
    "improve": "Improve the clarity, flow and word choice. Keep the meaning, voice and length about the same.",
    "simplify": "Rewrite it in simpler words and shorter sentences. Keep every important point.",
    "plain_language": "Rewrite it in plain language for a general reader: short sentences, common words, active voice, no jargon, "
    "and explain any term that has to stay.",
    "shorten": "Make it about half as long. Keep the key points and drop repetition.",
    "expand": "Expand it with more explanation and detail that follows from what is written. Do not add new facts.",
    "fix_grammar": "Correct spelling, grammar and punctuation only. Change nothing else.",
    "change_tone": "Rewrite it in the requested tone. Keep the meaning.",
}


def _build_edit(i: EditIn) -> list[Message]:
    rules = [EDIT_ACTIONS[i.action]]
    if i.action == "change_tone":
        rules.append(f"Tone: {i.tone}.")
    if i.reading_level:
        rules.append(f"Target reading level: {i.reading_level}.")
    if i.instructions:
        rules.append(f"Also: {i.instructions}")
    return [
        Message("system", f"You edit the user's text. {' '.join(rules)} {PLAIN}"),
        Message("user", i.text),
    ]


def _build_promptly(i: PromptlyIn) -> list[Message]:
    kind = {
        "general": "a general-purpose AI assistant",
        "text": "a text-writing AI model",
        "image": "an image-generation model (describe subject, style, composition, lighting and what to avoid)",
        "audio": "a text-to-speech or audio model (describe voice, pace, tone and pronunciation notes)",
        "video": "a video-generation model (describe scenes, motion, camera and duration)",
    }[i.use_for]
    base = f"Goal: {i.goal}\n"
    if i.existing_prompt:
        base += f"\nExisting prompt to improve:\n{i.existing_prompt}\n"
    return [
        Message(
            "system",
            f"You are an expert prompt writer. Write one clear, specific prompt for {kind}. State the role, the task, the context, "
            "the format of the answer and any limits. Add placeholders in [square brackets] for anything the user must fill in. "
            'Reply with one JSON object: {"prompt": "<the prompt>", "notes": ["<up to 4 short tips for using or adjusting it>"]}.',
        ),
        Message("user", base),
    ]


def _parse_promptly(raw: str, i: PromptlyIn, _ctx) -> dict:
    data = _json_from(raw)
    p = str(data.get("prompt", "")).strip()
    if len(p) < 10:
        raise ValueError("The prompt is missing or too short.")
    notes = [str(n).strip() for n in (data.get("notes") or []) if str(n).strip()][:4]
    return {"prompt": p, "notes": notes}


class Question(BaseModel):
    type: Literal["multiple_choice", "true_false", "short_answer"]
    question: str = Field(min_length=5, max_length=600)
    options: list[str] = Field(default_factory=list, max_length=6)
    answer: str = Field(min_length=1, max_length=600)
    explanation: str = Field("", max_length=800)

    @model_validator(mode="after")
    def _shape(self):
        if self.type == "multiple_choice":
            if not 3 <= len(self.options) <= 5:
                raise ValueError("A multiple-choice question needs 3 to 5 options.")
            if len({o.strip().lower() for o in self.options}) != len(self.options):
                raise ValueError("Options must differ.")
            hit = next(
                (o for o in self.options if o.strip().lower() == self.answer.strip().lower()), None
            )
            if (
                hit is None
                and len(self.answer.strip()) == 1
                and self.answer.strip().upper() in "ABCDE"
            ):
                idx = "ABCDE".index(self.answer.strip().upper())
                hit = self.options[idx] if idx < len(self.options) else None
            if hit is None:
                raise ValueError("The answer must be one of the options.")
            self.answer = hit
        elif self.type == "true_false":
            a = self.answer.strip().lower()
            if a not in ("true", "false"):
                raise ValueError("A true or false answer must be True or False.")
            self.answer, self.options = a.capitalize(), []
        else:
            self.options = []
        return self


def _build_assessment(i: AssessmentIn) -> list[Message]:
    types = ", ".join(t.replace("_", " ") for t in i.question_types)
    level = f" for {i.level}" if i.level else ""
    return [
        Message(
            "system",
            f"You write assessment questions{level}, {i.difficulty} difficulty. Use ONLY the material the user gives; do not "
            f"ask about anything it does not cover. Write {i.count} questions of these types: {types}. Every question must have "
            "one clearly correct answer and a one-sentence explanation. Multiple-choice questions have 4 options and the answer "
            "is the exact text of one option. True/false answers are the word True or False. Reply with one JSON object: "
            '{"title": "<short title>", "questions": [{"type": "multiple_choice|true_false|short_answer", "question": "...", '
            '"options": ["..."], "answer": "...", "explanation": "..."}]}.',
        ),
        Message("user", i.source),
    ]


def _parse_assessment(raw: str, i: AssessmentIn, _ctx) -> dict:
    data = _json_from(raw)
    good, dropped = [], 0
    for q in data.get("questions") or []:
        try:
            item = Question.model_validate(q)
        except ValidationError:
            dropped += 1
            continue
        if item.type in i.question_types:
            good.append(item.model_dump())
        else:
            dropped += 1
    if not good:
        raise ValueError("No usable questions were returned.")
    return {
        "title": str(data.get("title", "Assessment"))[:120] or "Assessment",
        "questions": good[: i.count],
        "dropped": dropped,
        "requested": i.count,
        "note": "Check every question and answer against your material before you use it.",
    }


def _rank(items: list[Standard], content: str, keep: int) -> list[Standard]:
    words = set(re.findall(r"[a-z]{4,}", content.lower()))
    scored = sorted(
        items, key=lambda s: -len(words & set(re.findall(r"[a-z]{4,}", s.title.lower())))
    )
    return scored[:keep]


async def _framework(org_id: uuid.UUID, fid: str) -> Framework:
    cfg = (await get_config().effective("tools.standards", org_id=org_id)).value
    fw = next((f for f in cfg.frameworks if f.id == fid), None)
    if fw is None:
        raise ToolRefused(422, "unknown_framework", "Choose one of the listed standards.")
    return fw


def _build_standards(i: StandardsIn, fw: Framework) -> list[Message]:
    if fw.items:
        pool = _rank(fw.items, i.content, 300) if len(fw.items) > 300 else fw.items
        catalogue = "\n".join(f"{s.code}: {s.title}" for s in pool)
        rule = (
            "Choose ONLY from this list of standards, using the exact code. If nothing fits, return an empty list.\n"
            f"{catalogue}\n"
        )
    else:
        rule = (
            "No list of standards is provided, so use only codes you are certain exist in this framework. If unsure, return an "
            "empty list rather than guess.\n"
        )
    return [
        Message(
            "system",
            f"You align learning content to the standards of: {fw.label}. {rule}"
            f"Return at most {i.max_matches} matches, the best first. For each give the code, its title, one sentence on why the "
            'content supports it, and a confidence of "high", "medium" or "low". Reply with one JSON object: '
            '{"matches": [{"code": "...", "title": "...", "reason": "...", "confidence": "high|medium|low"}]}.',
        ),
        Message("user", i.content),
    ]


def _parse_standards(raw: str, i: StandardsIn, fw: Framework) -> dict:
    data = _json_from(raw)
    known = {s.code.strip().lower(): s for s in fw.items}
    out, rejected = [], 0
    for m in data.get("matches") or []:
        code = str(m.get("code", "")).strip()
        if not code:
            continue
        conf = str(m.get("confidence", "low")).lower()
        conf = conf if conf in ("high", "medium", "low") else "low"
        if fw.items:
            hit = known.get(code.lower())
            if hit is None:
                rejected += 1
                continue
            out.append(
                {
                    "code": hit.code,
                    "title": hit.title,
                    "reason": str(m.get("reason", ""))[:400],
                    "confidence": conf,
                }
            )
        else:
            out.append(
                {
                    "code": code[:40],
                    "title": str(m.get("title", ""))[:300],
                    "reason": str(m.get("reason", ""))[:400],
                    "confidence": conf,
                }
            )
    return {
        "framework": fw.label,
        "verified": bool(fw.items),
        "matches": out[: i.max_matches],
        "rejected": rejected,
        "note": "Each code was checked against your catalogue of standards. A person should still confirm the fit."
        if fw.items
        else "These codes come from the AI and were NOT checked against a list. Confirm every code before you use it.",
    }


def _build_alt(i: AltTextIn) -> list[Message]:
    ctx = f" The picture appears in this context: {i.context}" if i.context else ""
    return [
        Message(
            "system",
            "You write alternative text for a picture, for people who cannot see it. Describe what matters for understanding the "
            "page, in one or two plain sentences, under 150 characters if you can. Do not start with 'image of' or 'picture of'. "
            "If the picture contains text, include that text. If it is purely decorative, reply exactly: DECORATIVE."
            + ctx,
        ),
        Message("user", "Write the alternative text.", images=((i.media_type, i.image_base64),)),
    ]


@dataclass(frozen=True)
class Spec:
    task: str
    build: object
    parse: object | None  # None: the answer is plain text
    json_mode: bool = False


SPECS: dict[str, Spec] = {
    "text": Spec("tool_text", _build_text, None),
    "translations": Spec("tool_translate", _build_translate, None),
    "editing": Spec("tool_edit", _build_edit, None),
    "promptly": Spec("tool_prompt", _build_promptly, _parse_promptly, True),
    "assessments": Spec("tool_assessment", _build_assessment, _parse_assessment, True),
    "standards": Spec("tool_standards", _build_standards, _parse_standards, True),
    "accessibility": Spec("alt_text", _build_alt, None),
}

# What we keep of an input. A picture is never kept; long text is kept in full because it is what the person made.
SECRETISH = {"image_base64"}


def _kept(inputs: dict) -> dict:
    return {k: ("(not kept)" if k in SECRETISH else v) for k, v in inputs.items()}


# --- running ------------------------------------------------------------------------------------------------------------------

REASONS = {
    "not_configured": (
        503,
        "not_configured",
        "This tool is not set up yet. Ask your administrator to choose a model for it.",
    ),
    "no_eligible_model": (
        503,
        "not_configured",
        "This tool is not set up yet. Ask your administrator to choose a model for it.",
    ),
    "budget_exceeded": (
        429,
        "budget_exceeded",
        "This organisation's AI budget for the month is used up.",
    ),
    "all_failed": (
        503,
        "ai_failed",
        "The AI service did not answer. Please try again in a moment.",
    ),
    "blocked_by_data_policy": (
        403,
        "blocked_by_data_policy",
        "Your organisation's data policy does not allow this.",
    ),
}


def _refusal(e: AIUnavailable) -> ToolRefused:
    if e.reason == "own_models_only":
        return ToolRefused(409, "own_models_only", f"{e} The AI step was skipped.")
    http, code, msg = REASONS.get(
        e.reason, (503, "ai_failed", "The AI service is not available right now.")
    )
    return ToolRefused(http, code, msg)


async def run_tool(
    org_id: uuid.UUID, user_id: uuid.UUID | None, plan_id: str, tool_id: str, raw_inputs: dict
) -> dict:
    """Run one tool and keep the result. Raises ToolRefused with a message for the person."""
    t = TOOLS.get(tool_id)
    if t is None or tool_id not in SPECS:
        raise ToolRefused(404, "unknown_tool", "There is no such tool.")
    av = (await availability_all(org_id, plan_id))[tool_id]
    if not av.ok and av.reason != "not_configured":
        raise ToolRefused(
            403 if av.reason != "limit_reached" else 429, av.reason or "unavailable", av.message
        )
    try:
        inputs = INPUTS[tool_id].model_validate(raw_inputs)
    except ValidationError as e:
        first = e.errors()[0]
        field = str(first["loc"][-1]) if first.get("loc") else None
        raise ToolRefused(
            422, "invalid_input", str(first["msg"]).removeprefix("Value error, "), field=field
        ) from None
    async with tenant_session(org_id) as db:
        recent = (
            await db.execute(
                text(
                    "SELECT count(*) FROM tool_runs WHERE created_at > now() - interval '1 minute'"
                )
            )
        ).scalar_one()
    if recent >= MAX_RUNS_PER_MINUTE:
        raise ToolRefused(
            429, "rate_limited", "You are running tools too quickly. Wait a minute and try again."
        )

    spec = SPECS[tool_id]
    ctx = await _framework(org_id, inputs.framework) if tool_id == "standards" else None  # type: ignore[attr-defined]
    messages = spec.build(inputs, ctx) if ctx is not None else spec.build(inputs)  # type: ignore[operator]
    gw = get_gateway()
    tokens_in = tokens_out = latency = 0
    resp = None
    output: dict | None = None
    err: str | None = None
    try:
        for attempt in (0, 1):
            resp = await gw.complete(
                LLMRequest(
                    spec.task, messages, org_id=org_id, plan_id=plan_id, json_mode=spec.json_mode
                )
            )
            tokens_in += resp.tokens_in
            tokens_out += resp.tokens_out
            latency += resp.latency_ms
            if spec.parse is None:
                body = _clean(resp.text)
                if not body:
                    err = "The model returned nothing."
                else:
                    output = {"text": body}
                    if tool_id == "accessibility":
                        decorative = body.strip().upper().strip(".") == "DECORATIVE"
                        output = {"text": "" if decorative else body, "decorative": decorative}
                break
            try:
                output = spec.parse(resp.text, inputs, ctx)  # type: ignore[operator]
                err = None
                break
            except (ValueError, KeyError, AttributeError, TypeError) as e:
                err = str(e)[:200] or "The answer was not in the expected shape."
                if attempt == 0:
                    messages = [
                        *messages,
                        Message("assistant", resp.text[:4000]),
                        Message(
                            "user",
                            f"That answer was not usable: {err} Reply again with only the corrected JSON object.",
                        ),
                    ]
    except AIUnavailable as e:
        raise _refusal(e) from None

    retention = (await data_policy.effective(org_id, plan_id)).retention_days
    now = datetime.now(UTC)
    status = "READY" if output is not None else "FAILED"
    run_id = uuid.uuid4()
    async with tenant_session(org_id) as db:
        db.add(
            ToolRun(
                id=run_id,
                organization_id=org_id,
                user_id=user_id,
                tool=tool_id,
                status=status,
                inputs=_kept(inputs.model_dump()),
                output=output or {},
                error_code=None if output is not None else "bad_output",
                provider_id=resp.provider_id if resp else None,
                model_id=resp.model_id if resp else None,
                byok=bool(resp and resp.byok),
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency,
                expires_at=now + timedelta(days=retention),
            )
        )
    if output is None:
        raise ToolRefused(
            502,
            "bad_output",
            "The AI did not return a usable answer, so nothing was counted. Try again, or reword your request.",
        )
    return {
        "id": str(run_id),
        "tool": tool_id,
        "output": output,
        "model_id": resp.model_id if resp else None,
        "byok": bool(resp and resp.byok),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "latency_ms": latency,
        "created_at": now,
    }


# --- history --------------------------------------------------------------------------------------------------------------------


def run_json(r: ToolRun, full: bool = True) -> dict:
    return {
        "id": str(r.id),
        "tool": r.tool,
        "status": r.status,
        "created_at": r.created_at,
        "expires_at": r.expires_at,
        "model_id": r.model_id,
        "byok": r.byok,
        **({"inputs": r.inputs, "output": r.output} if full else {}),
    }


async def list_runs(
    org_id: uuid.UUID, user_id: uuid.UUID | None, tool: str | None, limit: int = 20
) -> list[ToolRun]:
    async with tenant_session(org_id) as db:
        q = (
            select(ToolRun)
            .where(ToolRun.status == "READY")
            .order_by(ToolRun.created_at.desc())
            .limit(limit)
        )
        if tool:
            q = q.where(ToolRun.tool == tool)
        if user_id is not None:
            q = q.where(ToolRun.user_id == user_id)
        return list((await db.execute(q)).scalars())


async def purge_expired() -> int:
    """Delete runs past their retention. Safe to run as often as you like."""
    async with admin_session(
        actor_user_id=None, reason="tool run retention sweep", action="system.purge_tool_runs"
    ) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT id, organization_id FROM tool_runs WHERE expires_at < now() LIMIT 2000"
                )
            )
        ).all()
    n = 0
    for org_id in {r.organization_id for r in rows}:
        ids = [r.id for r in rows if r.organization_id == org_id]
        async with tenant_session(org_id) as db:
            res = await db.execute(text("DELETE FROM tool_runs WHERE id = ANY(:ids)"), {"ids": ids})
            n += res.rowcount or 0
    return n


@celery_app.task(name="tools.purge_expired")
def purge_expired_task() -> int:
    import asyncio

    async def run() -> int:
        try:
            return await purge_expired()
        finally:
            await dispose_engines()

    return asyncio.run(run())


celery_app.conf.beat_schedule = {
    **(celery_app.conf.beat_schedule or {}),
    "purge-expired-tool-runs": {"task": "tools.purge_expired", "schedule": 3600.0},
}
