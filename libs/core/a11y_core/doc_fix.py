"""The guided-fix plan for a document (ADR 0022, 0026): what a person wants changed, validated against what the file contains.

A plan is plain data, never code: a title, a language, alt text per image, a level per heading, which tables have a header row,
and (PowerPoint) a title for each untitled slide. It is checked here, in core, so the API can refuse a bad plan immediately
(using the structure stored with the audit) and the worker checks it again against the real file before applying anything.

The same plan is used for PDF, Word and PowerPoint; the ids say what they point at. A PDF id is an object number
(``12-0``); Word and PowerPoint ids are ``img:3`` (image), ``p:14`` (heading paragraph), ``tbl:2`` (table), ``sl:5`` (slide)."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

LANG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,3}$")
ID = re.compile(r"^(\d{1,9}-\d{1,5}|(img|p|tbl|sl):\d{1,6})$")
MAX_EDITS = 500


class FixPlan(BaseModel):
    title: str | None = Field(None, max_length=200, description="The document title")
    language: str | None = Field(
        None, max_length=35, description="A language code such as en, en-GB or hi"
    )
    alt: dict[str, str] = Field(default_factory=dict, description="Alternative text by figure id")
    heading_levels: dict[str, int] = Field(
        default_factory=dict, description="New level (1 to 6) by heading id"
    )
    table_headers: list[str] = Field(
        default_factory=list, description="Ids of tables whose first row is a header row"
    )
    slide_titles: dict[str, str] = Field(
        default_factory=dict, description="A title for each slide that has none, by slide id"
    )

    @field_validator("title")
    @classmethod
    def _title(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and not LANG.match(v):
            raise ValueError("Enter a language code such as en, en-GB or hi.")
        return v or None

    @field_validator("alt")
    @classmethod
    def _alt(cls, v: dict[str, str]) -> dict[str, str]:
        out = {}
        for k, t in v.items():
            t = " ".join((t or "").split())
            if not t:
                continue  # blank means "no change"
            if len(t) > 1000:
                raise ValueError(
                    "Alternative text can be at most 1000 characters. Keep it short: say what the image shows or is for."
                )
            out[k] = t
        return out

    @field_validator("heading_levels")
    @classmethod
    def _levels(cls, v: dict[str, int]) -> dict[str, int]:
        for lvl in v.values():
            if not 1 <= lvl <= 6:
                raise ValueError("A heading level is a number from 1 to 6.")
        return v

    @field_validator("table_headers")
    @classmethod
    def _tables(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @field_validator("slide_titles")
    @classmethod
    def _slide_titles(cls, v: dict[str, str]) -> dict[str, str]:
        out = {}
        for k, t in v.items():
            t = " ".join((t or "").split())
            if not t:
                continue
            if len(t) > 200:
                raise ValueError("A slide title can be at most 200 characters. Keep it short.")
            out[k] = t
        return out

    def is_empty(self) -> bool:
        return not (
            self.title
            or self.language
            or self.alt
            or self.heading_levels
            or self.table_headers
            or self.slide_titles
        )

    def edit_count(self) -> int:
        return (
            sum(1 for x in (self.title, self.language) if x)
            + len(self.alt)
            + len(self.heading_levels)
            + len(self.table_headers)
            + len(self.slide_titles)
        )


def check_against(plan: FixPlan, structure: dict) -> list[str]:
    """Problems, in plain words, between a plan and the structure read from the file. Empty list = fine."""
    office = structure.get("kind") in ("docx", "pptx")
    if not office and (plan.table_headers or plan.slide_titles):
        return ["Table header rows and slide titles can only be set in Word and PowerPoint files."]
    if office and structure["kind"] == "docx" and plan.slide_titles:
        return ["Slide titles can only be set in PowerPoint files."]
    if office and structure["kind"] == "pptx" and plan.heading_levels:
        return ["Heading levels can only be changed in Word and PDF files."]
    problems: list[str] = []
    if (plan.alt or plan.heading_levels) and not structure.get("has_structure"):
        return [
            "This file has no tags, so image descriptions and heading levels cannot be changed here."
        ]
    if plan.edit_count() > MAX_EDITS:
        problems.append(
            f"That is more than {MAX_EDITS} changes at once. Apply some first, then continue."
        )
    figures = {f["id"]: f for f in structure.get("figures", []) if f.get("editable")}
    headings = {h["id"]: h for h in structure.get("headings", []) if h.get("editable")}
    tables = {t["id"]: t for t in structure.get("tables", []) if t.get("editable")}
    slides = {s["id"]: s for s in structure.get("slides", []) if s.get("editable")}
    for fid in plan.alt:
        if not ID.match(fid) or fid not in figures:
            problems.append(
                "One of the images you described is no longer in the file. Reload the page and try again."
            )
            break
    for hid in plan.heading_levels:
        if not ID.match(hid) or hid not in headings:
            problems.append(
                "One of the headings you changed is no longer in the file. Reload the page and try again."
            )
            break
    for tid in plan.table_headers:
        if not ID.match(tid) or tid not in tables:
            problems.append(
                "One of the tables you chose is no longer in the file. Reload the page and try again."
            )
            break
    for sid in plan.slide_titles:
        if not ID.match(sid) or sid not in slides:
            problems.append(
                "One of the slides you titled is no longer in the file, or already has a title. Reload the page and try again."
            )
            break
    return problems
