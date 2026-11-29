import type { Page } from "@playwright/test";

export interface MockDoc { id: string; filename: string; kind: string; size_bytes: number; status: string; reject_detail: string | null; page_count: number | null; created_at: string; expires_at: string; ready: boolean; latest_audit: unknown }

const doc = (id: string, filename: string, status: string, extra: Partial<MockDoc> = {}): MockDoc => ({
  id, filename, kind: filename.split(".").pop() ?? "pdf", size_bytes: 2_411_724, status, reject_detail: null, page_count: status === "CLEAN" ? 12 : null,
  created_at: "2026-11-28T08:00:00Z", expires_at: "2026-12-28T08:00:00Z", ready: status === "CLEAN", latest_audit: null, ...extra,
});

const finding = (id: string, severity: string, title: string, extra: Record<string, unknown> = {}) => ({
  id, rule_id: "7.3-1", source: "verapdf", severity, title, explanation: "A screen reader user cannot tell what an image shows unless it has a text description.",
  how_to_fix: "Add alternative text to each meaningful image.", wcag: ["1.1.1"], needs_human: false, count: 1, pages: [], pages_total: 0, examples: [], explained: true, ...extra,
});
export const AUDIT_DONE = {
  id: "a1", document_id: "d1", standard: "PDF_UA_1", status: "SUCCEEDED", pages: 12, error_code: null, error_detail: null, created_at: "2026-11-28T09:00:00Z", finished_at: "2026-11-28T09:00:20Z",
  summary: {
    standard: "PDF/UA-1", verdict: "problems_found", findings: 3, by_severity: { critical: 1, serious: 1, moderate: 1, minor: 0 }, needs_a_person: 1, rules_passed: 90, rules_failed: 3,
    caveat: "Automated checks find only part of what makes a PDF accessible. They cannot judge whether alternative text is meaningful, so a person still needs to review the file.",
    facts: { pages: 12, tagged: true, has_structure: true, language: null, has_title: true, has_bookmarks: false, image_only_pages: 2 },
  },
};
export const AUDIT_DETAIL = {
  ...AUDIT_DONE,
  document: { id: "d1", filename: "annual-report.pdf", kind: "pdf", page_count: 12 },
  findings: [
    finding("f1", "critical", "Some pages are pictures of text (scanned pages)", { rule_id: "direct:image-only-pages", source: "direct", pages: [3, 4], pages_total: 2, count: 2, how_to_fix: "Run text recognition (OCR) on the file." }),
    finding("f2", "serious", "Images have no alternative text", { needs_human: true, count: 4, pages: [1, 2, 5], pages_total: 3, examples: [{ where: "root/document[0]/StructTreeRoot[0]/K[0]/Figure", message: "Figure tag has no alternative text" }] }),
    finding("f3", "moderate", "Heading levels are skipped or do not start at level 1", { rule_id: "7.4.2-1", wcag: ["1.3.1", "2.4.6"] }),
  ],
};

export const FIX_STATE = {
  document: { id: "d1", filename: "annual-report.pdf", page_count: 12 },
  audit_id: "a1",
  structure: {
    has_structure: true, title: "", language: "", pages: 12, truncated: false,
    figures: [{ id: "34-0", editable: true, page: 2, alt: "" }, { id: "40-0", editable: true, page: 5, alt: "Old description of the chart" }],
    headings: [
      { id: "27-0", editable: true, page: 1, level: 1, text: "Annual report" },
      { id: "31-0", editable: true, page: 1, level: 3, text: "Our results" },
    ],
  },
  fix: null as null | Record<string, unknown>,
};
export const FIX_READY = {
  id: "fx1", status: "READY", plan: {}, pages: 12, result_document_id: "copy1", error_code: null, error_detail: null,
  result: {
    edits: 4, before: { findings: 4, by_severity: { critical: 0, serious: 2, moderate: 1, minor: 1 } }, after: { findings: 1, by_severity: { critical: 0, serious: 0, moderate: 0, minor: 1 } },
    resolved: [{ rule_id: "7.2-29", title: "The document language is missing or invalid", severity: "serious" }, { rule_id: "7.3-1", title: "Images have no alternative text", severity: "serious" }, { rule_id: "7.4.2-1", title: "Heading levels are skipped", severity: "moderate" }],
    remaining: [{ rule_id: "5-1", title: "The PDF does not state that it follows the accessible PDF standard", severity: "minor" }],
  },
};

const OFFICE_AI = { available: true, why: "" };
export const WORD_FIX_STATE = {
  document: { id: "d4", filename: "minutes.docx", page_count: 3, kind: "docx" },
  audit_id: "a1",
  structure: {
    kind: "docx", has_structure: true, title: "", language: null, truncated: false,
    figures: [
      { id: "img:1", kind: "image", where: "Image 1", page: null, alt: "", state: "missing", context: "Before the image: Revenue grew. After the image: Figure: revenue by region.", editable: true },
      { id: "img:2", kind: "image", where: "Image 2", page: null, alt: "Picture 3", state: "filename", context: "", editable: true },
    ],
    headings: [{ id: "p:1", editable: true, page: null, level: 1, text: "Annual report" }, { id: "p:5", editable: true, page: null, level: 3, text: "Next steps" }],
    tables: [{ id: "tbl:1", where: "Table 1, starting “Region”", page: null, has_header: false, rows: 3, editable: true }],
    slides: [],
  },
  fix: null as null | Record<string, unknown>,
  ai: OFFICE_AI,
};
export const PPTX_FIX_STATE = {
  document: { id: "d5", filename: "deck.pptx", page_count: 12, kind: "pptx" },
  audit_id: "a1",
  structure: {
    kind: "pptx", has_structure: true, title: "Deck", language: "en-US", truncated: false,
    figures: [{ id: "img:1", kind: "image", where: "Slide 3: Picture 2", page: 3, alt: "", state: "missing", context: "Quarterly revenue by region", editable: true }],
    headings: [],
    tables: [],
    slides: [
      { id: "sl:3", number: 3, title: "", text: "Quarterly revenue by region", editable: true },
      { id: "sl:4", number: 4, title: "", text: "", editable: true },
      { id: "sl:5", number: 5, title: "Outlook", text: "Outlook", editable: false },
    ],
  },
  fix: null as null | Record<string, unknown>,
  ai: OFFICE_AI,
};
export const AI_READY = {
  id: "ai1", status: "READY", error_code: null, error_detail: null,
  result: {
    title: "Minutes of the board meeting", language: "en-GB",
    alt: { "img:1": { text: "A bar chart of revenue by region", source: "picture" } },
    heading_levels: { "p:5": 2 }, table_headers: ["tbl:1"], slide_titles: {},
    skipped: [{ id: "img:2", why: "The words around this image do not say what it shows. Describe it yourself." }],
    notes: [], pictures_sent: 1, ai_calls: 2,
  },
};

const officeFinding = (id: string, severity: string, title: string, rule: string, extra: Record<string, unknown> = {}) => ({
  id, rule_id: rule, source: "direct", severity, title, explanation: "A screen reader user cannot tell what a picture shows unless it has a text description.",
  how_to_fix: "Right-click the image and choose View Alt Text, then say in a sentence what it shows.", wcag: ["1.1.1"], needs_human: false, count: 1, pages: [], pages_total: 0,
  examples: [{ where: "Image 2 (near “Revenue grew”)", message: "" }], explained: true, ...extra,
});
const officeAudit = (kind: "docx" | "pptx", filename: string, facts: Record<string, unknown>, findings: unknown[]) => ({
  ...AUDIT_DONE, pages: kind === "docx" ? 3 : 12, status: "SUCCEEDED", document: { id: kind === "docx" ? "d4" : "d5", filename, kind, page_count: kind === "docx" ? 3 : 12 },
  summary: {
    standard: kind === "docx" ? "Word accessibility checks" : "PowerPoint accessibility checks", verdict: "problems_found", findings: findings.length,
    by_severity: { critical: 0, serious: 2, moderate: 1, minor: 0 }, needs_a_person: 1, rules_passed: 9, rules_failed: findings.length, facts,
    caveat: "Automated checks find only part of what makes a document accessible. They cannot judge whether alternative text is meaningful, so a person still needs to review the file.",
  },
  findings,
});
export const DOCX_DETAIL = officeAudit("docx", "minutes.docx", { pages: 3, pages_are_estimated: true, title: false, language: "en-GB", headings: 4, images: 2, tables: 1, words: 1180 }, [
  officeFinding("o1", "serious", "Images have no alternative text", "docx:image-no-alt", { needs_human: true }),
  officeFinding("o2", "serious", "The document has no title", "docx:no-title", { wcag: ["2.4.2"], examples: [{ where: "No title in the file's properties", message: "" }], explanation: "A screen reader announces the title when the file opens." }),
  officeFinding("o3", "moderate", "Heading levels are skipped", "docx:heading-skip", { wcag: ["1.3.1", "2.4.6"], examples: [{ where: "“Next steps”: Heading 3 comes after Heading 1", message: "" }] }),
]);
export const PPTX_DETAIL = officeAudit("pptx", "deck.pptx", { pages: 12, slides: 12, slides_without_title: 2, hidden_slides: 0, title: true, language: "en-US", images: 5, tables: 1, charts: 1, media: 0 }, [
  officeFinding("o4", "serious", "Slides have no title", "pptx:slide-no-title", { wcag: ["2.4.2", "1.3.1"], count: 2, pages: [3, 4], pages_total: 2, examples: [{ where: "Slide 3", message: "" }, { where: "Slide 4", message: "" }], explanation: "Screen reader users navigate a presentation by its slide titles." }),
  officeFinding("o5", "serious", "Charts and diagrams have no alternative text", "pptx:chart-no-alt", { needs_human: true, pages: [7], pages_total: 1, examples: [{ where: "Slide 7: Chart 4", message: "" }] }),
  officeFinding("o6", "moderate", "Some text is very small", "pptx:small-text", { wcag: [], count: 3, pages: [9], pages_total: 1, examples: [{ where: "Slide 9: “Footnote” is 8 pt", message: "" }] }),
]);

export const docState = {
  aiAvailability: { available: true, why: "" } as Record<string, unknown>,
  aiRun: null as null | Record<string, unknown>,
  aiReady: null as null | Record<string, unknown>, // what a finished run says; the default is AI_READY
  aiStarts: 0,
  aiStartError: null as null | { status: number; json: Record<string, unknown> },
  fixState: FIX_STATE as Record<string, unknown>,
  fixSaved: [] as Record<string, unknown>[],
  fixBuilds: 0,
  fixBuildError: null as null | { status: number; json: Record<string, unknown> },
  fixLoadError: null as null | { status: number; json: Record<string, unknown> },
  auditsStarted: [] as string[],
  auditError: null as null | { status: number; json: Record<string, unknown> },
  auditDetail: AUDIT_DETAIL as Record<string, unknown>,
  docs: [] as MockDoc[],
  uploads: [] as { filename: string; bytes: number }[],
  deleted: [] as string[],
  downloads: [] as string[],
  uploadError: null as null | { status: number; json: Record<string, unknown> },
  policy: { enabled: true, kinds: [{ kind: "pdf", max_mb: 50 }, { kind: "docx", max_mb: 25 }], max_pages: 500, retention_days: 30 },
};

export function resetDocs() {
  docState.docs = [
    doc("d1", "annual-report.pdf", "CLEAN"),
    doc("d2", "scan-copy.pdf", "REJECTED", { reject_detail: "That PDF is password-protected. Remove the password and upload it again." }),
    doc("d4", "minutes.docx", "CLEAN", { page_count: 3 }),
    doc("d5", "deck.pptx", "CLEAN", { page_count: 12 }),
    doc("d3", "board-pack.docx", "FAILED", { reject_detail: "We could not finish checking this file because of a problem on our side. Nothing was charged. Please try again later." }),
  ];
  docState.uploads = [];
  docState.deleted = [];
  docState.downloads = [];
  docState.uploadError = null;
  docState.fixState = FIX_STATE;
  docState.fixSaved = [];
  docState.fixBuilds = 0;
  docState.fixBuildError = null;
  docState.fixLoadError = null;
  docState.aiAvailability = { available: true, why: "" };
  docState.aiRun = null;
  docState.aiReady = null;
  docState.aiStarts = 0;
  docState.aiStartError = null;
  docState.auditsStarted = [];
  docState.auditError = null;
  docState.auditDetail = AUDIT_DETAIL;
  docState.policy.enabled = true;
}
resetDocs();

/** A new upload moves UPLOADED -> SCANNING -> CLEAN as the list is polled, like the real checker would. */
export async function mockDocumentApi(page: Page) {
  await page.route(/\/api\/documents\/[^/?]+\/fix$/, (r) => {
    if (r.request().method() === "PUT") {
      const plan = r.request().postDataJSON() as Record<string, unknown>;
      docState.fixSaved.push(plan);
      docState.fixState = { ...docState.fixState, fix: { id: "fx1", status: "DRAFT", plan, pages: null, result: {}, result_document_id: null, error_code: null, error_detail: null } };
      return r.fulfill({ json: (docState.fixState as { fix: unknown }).fix });
    }
    if (docState.fixLoadError) return r.fulfill({ status: docState.fixLoadError.status, json: docState.fixLoadError.json });
    // a queued build moves to running and then ready as the page polls, like the real worker
    const fx = (docState.fixState as { fix: { status?: string } | null }).fix;
    if (fx?.status === "QUEUED") docState.fixState = { ...docState.fixState, fix: { ...fx, status: "RUNNING" } };
    else if (fx?.status === "RUNNING") docState.fixState = { ...docState.fixState, fix: { ...FIX_READY, plan: (fx as { plan?: unknown }).plan } };
    return r.fulfill({ json: docState.fixState });
  });
  await page.route(/\/api\/documents\/[^/?]+\/fix\/ai$/, (r) => {
    if (r.request().method() === "POST") {
      if (docState.aiStartError) return r.fulfill({ status: docState.aiStartError.status, json: docState.aiStartError.json });
      docState.aiStarts += 1;
      docState.aiRun = { id: "ai1", status: "QUEUED", result: {}, error_code: null, error_detail: null };
      return r.fulfill({ status: 202, json: docState.aiRun });
    }
    // a queued run moves to running and then ready as the page polls, like the real worker
    const run = docState.aiRun as { status: string } | null;
    if (run?.status === "QUEUED") docState.aiRun = { ...run, status: "RUNNING" };
    else if (run?.status === "RUNNING") docState.aiRun = docState.aiReady ?? AI_READY;
    return r.fulfill({ json: { availability: docState.aiAvailability, run: docState.aiRun } });
  });
  await page.route(/\/api\/documents\/[^/?]+\/fix\/build$/, (r) => {
    if (docState.fixBuildError) return r.fulfill({ status: docState.fixBuildError.status, json: docState.fixBuildError.json });
    docState.fixBuilds += 1;
    const fx = (docState.fixState as { fix: Record<string, unknown> | null }).fix;
    docState.fixState = { ...docState.fixState, fix: { ...(fx ?? {}), id: "fx1", status: "QUEUED", pages: 12, result: {}, result_document_id: null, error_code: null, error_detail: null } };
    return r.fulfill({ status: 202, json: (docState.fixState as { fix: unknown }).fix });
  });
  await page.route(/\/api\/documents\/[^/?]+\/audits$/, (r) => {
    if (docState.auditError) return r.fulfill({ status: docState.auditError.status, json: docState.auditError.json });
    const id = r.request().url().split("/").slice(-2)[0] ?? "";
    docState.auditsStarted.push(id);
    docState.docs = docState.docs.map((d) => (d.id === id ? { ...d, latest_audit: { ...AUDIT_DONE, status: "RUNNING", summary: {} } } : d));
    return r.fulfill({ status: 202, json: { ...AUDIT_DONE, status: "QUEUED", summary: {} } });
  });
  await page.route(/\/api\/documents\/[^/?]+\/audits\/[^/?]+$/, (r) => r.fulfill({ json: docState.auditDetail }));
  await page.route(/\/api\/documents\/[^/?]+\/download$/, (r) => {
    docState.downloads.push(r.request().url().split("/").slice(-2)[0] ?? "");
    return r.fulfill({ status: 200, body: "%PDF-1.7 fake", headers: { "content-type": "application/pdf", "content-disposition": 'attachment; filename="annual-report.pdf"' } });
  });
  await page.route(/\/api\/documents\/[^/?]+$/, (r) => {
    const id = r.request().url().split("/").pop() ?? "";
    if (r.request().method() === "DELETE") {
      docState.deleted.push(id);
      docState.docs = docState.docs.filter((d) => d.id !== id);
      return r.fulfill({ status: 204, body: "" });
    }
    return r.fulfill({ json: docState.docs.find((d) => d.id === id) });
  });
  await page.route(/\/api\/documents(\?.*)?$/, (r) => {
    if (r.request().method() === "POST") {
      if (docState.uploadError) return r.fulfill({ status: docState.uploadError.status, json: docState.uploadError.json });
      const name = new URL(r.request().url()).searchParams.get("filename") ?? "file";
      docState.uploads.push({ filename: name, bytes: r.request().postDataBuffer()?.length ?? 0 });
      const d = doc(`new-${docState.uploads.length}`, name, "UPLOADED", { created_at: new Date().toISOString() });
      docState.docs = [d, ...docState.docs];
      return r.fulfill({ status: 202, json: d });
    }
    docState.docs = docState.docs.map((d) => ((d.latest_audit as { status?: string } | null)?.status === "RUNNING" ? { ...d, latest_audit: AUDIT_DONE } : d));
    docState.docs = docState.docs.map((d) => (d.status === "UPLOADED" ? { ...d, status: "SCANNING" } : d.status === "SCANNING" ? { ...d, status: "CLEAN", ready: true, page_count: 3 } : d));
    return r.fulfill({ json: docState.docs });
  });
  // Registered last: Playwright tries the newest route first, and /documents/policy must not be taken for a document id.
  await page.route(/\/api\/documents\/policy$/, (r) => r.fulfill({ json: docState.policy }));
}
