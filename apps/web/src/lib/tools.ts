/** The AI tools hub: shapes from /tools, and the form for each tool. The server checks every input again. */
export type ToolReason = "flag_off" | "coming_soon" | "switched_off" | "not_in_plan" | "limit_reached" | "not_configured" | null;

export interface ToolCard {
  id: string; label: string; blurb: string; group: string;
  available: boolean; reason: ToolReason; message: string; used: number; limit: number | null;
}
export interface Catalogue { enabled: boolean; upgrade_url: string; tools: ToolCard[]; frameworks: { id: string; label: string; verified: boolean }[] }

export interface RunResult {
  id: string; tool: string; output: Record<string, unknown>; model_id: string | null; byok: boolean;
  tokens_in: number; tokens_out: number; latency_ms: number; created_at: string;
}
export interface RunRow { id: string; tool: string; created_at: string; expires_at: string; model_id: string | null; byok: boolean; inputs: Record<string, unknown>; output: Record<string, unknown> }

export interface Option { id: string; label: string }
export type Field =
  | { kind: "text" | "textarea"; name: string; label: string; required?: boolean; description?: string; rows?: number }
  | { kind: "number"; name: string; label: string; min: number; max: number; description?: string }
  | { kind: "select"; name: string; label: string; options: Option[]; description?: string }
  | { kind: "checkboxes"; name: string; label: string; options: Option[]; description?: string }
  | { kind: "checkbox"; name: string; label: string; description?: string }
  | { kind: "framework"; name: string; label: string }
  | { kind: "image"; name: string; label: string; description?: string };

export interface Form { title: string; intro: string; submit: string; fields: Field[]; defaults: Record<string, unknown> }

const TONES: Option[] = [
  { id: "neutral", label: "Neutral" }, { id: "friendly", label: "Friendly" }, { id: "formal", label: "Formal" },
  { id: "persuasive", label: "Persuasive" }, { id: "plain", label: "Plain and simple" },
];

export const FORMS: Record<string, Form> = {
  text: {
    title: "Generate Text", submit: "Generate text",
    intro: "Describe what you need. Review and edit the result before you use it.",
    defaults: { prompt: "", tone: "neutral", length: "medium", audience: "", reading_level: "" },
    fields: [
      { kind: "textarea", name: "prompt", label: "What should it say?", required: true, rows: 6, description: "For example: A short email telling parents that school reopens on Monday." },
      { kind: "select", name: "tone", label: "Tone", options: TONES },
      { kind: "select", name: "length", label: "Length", options: [{ id: "short", label: "Short (about 100 words)" }, { id: "medium", label: "Medium (about 300 words)" }, { id: "long", label: "Long (about 700 words)" }] },
      { kind: "text", name: "audience", label: "Who is it for? (optional)" },
      { kind: "text", name: "reading_level", label: "Reading level (optional)", description: "For example: grade 6, or plain English." },
    ],
  },
  translations: {
    title: "Generate Translations", submit: "Translate",
    intro: "Translate text and keep its meaning. A fluent speaker should check anything important.",
    defaults: { text: "", target_language: "", source_language: "", keep_formatting: true },
    fields: [
      { kind: "textarea", name: "text", label: "Text to translate", required: true, rows: 8 },
      { kind: "text", name: "target_language", label: "Translate into", required: true, description: "For example: French, Hindi or Brazilian Portuguese." },
      { kind: "text", name: "source_language", label: "Translate from (optional)", description: "Leave empty to detect it." },
      { kind: "checkbox", name: "keep_formatting", label: "Keep line breaks, lists and markup" },
    ],
  },
  editing: {
    title: "Content Editing", submit: "Edit the text",
    intro: "Paste your text and choose what should change. Your original is never altered.",
    defaults: { text: "", action: "improve", instructions: "", reading_level: "", tone: "neutral" },
    fields: [
      { kind: "textarea", name: "text", label: "Your text", required: true, rows: 8 },
      { kind: "select", name: "action", label: "What should change?", options: [
        { id: "improve", label: "Improve clarity and flow" }, { id: "simplify", label: "Simplify" }, { id: "plain_language", label: "Rewrite in plain language" },
        { id: "shorten", label: "Shorten" }, { id: "expand", label: "Expand" }, { id: "fix_grammar", label: "Fix spelling and grammar only" }, { id: "change_tone", label: "Change the tone" },
      ] },
      { kind: "select", name: "tone", label: "Tone (used when you change the tone)", options: TONES },
      { kind: "text", name: "reading_level", label: "Reading level (optional)" },
      { kind: "text", name: "instructions", label: "Anything else? (optional)" },
    ],
  },
  promptly: {
    title: "Promptly", submit: "Write the prompt",
    intro: "Say what you want to achieve, or paste a prompt to improve. You get a clear prompt you can reuse.",
    defaults: { goal: "", use_for: "general", existing_prompt: "" },
    fields: [
      { kind: "textarea", name: "goal", label: "What do you want to achieve?", required: true, rows: 4 },
      { kind: "select", name: "use_for", label: "What will the prompt be used for?", options: [{ id: "general", label: "A general AI assistant" }, { id: "text", label: "Writing text" }, { id: "image", label: "Making an image" }, { id: "audio", label: "Making audio" }, { id: "video", label: "Making video" }] },
      { kind: "textarea", name: "existing_prompt", label: "A prompt to improve (optional)", rows: 5 },
    ],
  },
  assessments: {
    title: "Generate Assessments", submit: "Generate questions",
    intro: "Paste the material you teach from. Questions use only that material. Check every question and answer before you use them.",
    defaults: { source: "", question_types: ["multiple_choice"], count: 5, level: "", difficulty: "medium" },
    fields: [
      { kind: "textarea", name: "source", label: "Your material", required: true, rows: 10 },
      { kind: "checkboxes", name: "question_types", label: "Kinds of question", options: [{ id: "multiple_choice", label: "Multiple choice" }, { id: "true_false", label: "True or false" }, { id: "short_answer", label: "Short answer" }] },
      { kind: "number", name: "count", label: "How many questions", min: 1, max: 20 },
      { kind: "select", name: "difficulty", label: "Difficulty", options: [{ id: "easy", label: "Easy" }, { id: "medium", label: "Medium" }, { id: "hard", label: "Hard" }] },
      { kind: "text", name: "level", label: "Learner level (optional)", description: "For example: grade 7, or first-year university." },
    ],
  },
  standards: {
    title: "Standards Alignment", submit: "Find matching standards",
    intro: "Paste your learning content and choose a set of standards. A person should always confirm the fit.",
    defaults: { content: "", framework: "", max_matches: 5 },
    fields: [
      { kind: "textarea", name: "content", label: "Learning content", required: true, rows: 10 },
      { kind: "framework", name: "framework", label: "Standards" },
      { kind: "number", name: "max_matches", label: "Most matches to return", min: 1, max: 10 },
    ],
  },
  accessibility: {
    title: "Accessibility Service", submit: "Write alternative text",
    intro: "Check a website or a document from your workspace, or get alternative text for a picture here.",
    defaults: { image: null, context: "" },
    fields: [
      { kind: "image", name: "image", label: "Picture", description: "PNG, JPEG, WebP or GIF, up to 4 MB." },
      { kind: "text", name: "context", label: "Where will the picture appear? (optional)", description: "A few words about the page help the description fit." },
    ],
  },
};

export const REASON_LABEL: Record<string, string> = {
  not_in_plan: "Not part of your plan", coming_soon: "Coming soon", switched_off: "Switched off", limit_reached: "Monthly limit reached",
  not_configured: "Not set up yet", flag_off: "Switched off",
};

export const stamp = (iso: string) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
