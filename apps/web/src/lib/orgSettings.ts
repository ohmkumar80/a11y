/** The organisation settings areas. The settings navigation, the overview page and the tips panel all read this list. */
export const ORG_SECTIONS = [
  { href: "/org", label: "Overview", blurb: "Your plan, your team and how you sign in.", match: [] },
  { href: "/org/data-policy", label: "Data policy", blurb: "How long documents are kept, where they are stored, who may open them and whether AI may process them.", match: [] },
  { href: "/org/security", label: "Security", blurb: "Keep files in your own bucket, use your own AI models, and see every change made to these settings.", match: ["/org/ai"] },
  { href: "/org/ai-usage", label: "AI usage", blurb: "How much AI your organisation has used, for what, and how far each AI tool is into its monthly limit.", match: [] },
  { href: "/org/api", label: "API keys", blurb: "Let your own systems start scans and read results.", match: [] },
  { href: "/org/webhooks", label: "Webhooks", blurb: "Get a signed message at your own address when a scan or report finishes.", match: [] },
] as const;

export interface OrgTip { title: string; body: string }

const OVERVIEW: OrgTip[] = [
  { title: "Start here", body: "Use the settings bar above to move between areas. Each area saves on its own, so changing one never affects another." },
  { title: "Inviting people", body: "Choose Member for people who run scans and read results. Choose Administrator only for people who should manage these settings." },
  { title: "Protect your own sign-in", body: "Set up two-step verification under “Your security” further down this page, so a leaked password alone cannot open your account." },
];

/** Tips for each page, longest matching path first. Everything stated here is what the page itself does. */
const TIPS: [string, OrgTip[]][] = [
  ["/org/security/storage", [
    { title: "Before you connect", body: "Create the bucket first, then a key that can use only that bucket. The permissions to give the key are listed on this page, ready to copy." },
    { title: "Test, then save", body: "Run the connection test before relying on it. The secret key is never shown again once you save, so keep your own copy in a secret manager." },
    { title: "Files already stored", body: "Connecting a bucket affects new files. Check the status panel to see what is stored where." },
  ]],
  ["/org/security/models", [
    { title: "One model per kind of input", body: "Choose which of your models handles text, images, audio and video. Any kind you leave empty uses the platform's AI unless you turn on “Use only my own models”." },
    { title: "Fallback", body: "Allow the platform's AI to step in if your model fails, so work is not blocked. Switch this off if no data may ever leave your accounts." },
    { title: "Keys stay private", body: "Keys you enter are stored encrypted and are never shown again." },
  ]],
  ["/org/security", [
    { title: "What this page shows", body: "A summary of storage, AI models and data policy, with the latest changes underneath. Open a card to change that setting." },
    { title: "Enterprise features", body: "Your own bucket and your own AI models are part of the Enterprise plan. Cards on other plans link to the plans page." },
    { title: "Who did what", body: "Every change is recorded with the time and the person, so you can answer an auditor without searching." },
  ]],
  ["/org/ai", [
    { title: "Newer page available", body: "This is the older provider list. The newer security settings let you set one model per kind of input, which is usually clearer." },
    { title: "Test your connection", body: "Use the test on this page after any change to confirm the provider answers before your team depends on it." },
  ]],
  ["/org/data-policy", [
    { title: "The strictest rule wins", body: "The policy in force is the stricter of what your plan allows and what you choose here. The “in force now” panel shows the result." },
    { title: "Shorter retention applies to existing files", body: "If you shorten how long files are kept, files already stored are held to the new, shorter time too." },
    { title: "AI is off until you turn it on", body: "Nothing in your documents is sent to an AI provider unless you allow it. Tick the provider options to narrow it further." },
    { title: "Delete everything", body: "This erases every stored document in every region and cannot be undone. Use it only when you are sure." },
  ]],
  ["/org/ai-usage", [
    { title: "Totals only", body: "This page shows counts and tokens. It never shows what anyone wrote or what an answer said." },
    { title: "Monthly limits", body: "Limits count from the first of the month, whichever period you choose above." },
    { title: "Near a limit?", body: "The table shows each tool’s runs against its monthly limit." },
  ]],
  ["/org/api", [
    { title: "Copy the key now", body: "A new key is shown once. We keep only a fingerprint, so a lost key must be replaced, not recovered." },
    { title: "One key per system", body: "Name each key for where it is used, such as “Build pipeline”. Then you can remove one without breaking the others." },
    { title: "Set an expiry", body: "Keys that expire limit the damage if one leaks. Rotate before the date." },
  ]],
  ["/org/webhooks", [
    { title: "Use an https address", body: "The address must start with https:// and must be reachable from the internet. Private network addresses are not allowed." },
    { title: "Check the signature", body: "Each message is signed with your secret. Verify it before trusting the request. The secret is shown once, so store it safely." },
    { title: "Deliveries", body: "Select a webhook to see its recent deliveries and to retry one that failed." },
  ]],
  ["/org", OVERVIEW],
];

export function tipsFor(path: string): OrgTip[] {
  const p = path.length > 1 ? path.replace(/\/+$/, "") : path;
  return (TIPS.find(([prefix]) => p === prefix || p.startsWith(`${prefix}/`)) ?? ["", []])[1];
}

export function isCurrentSection(path: string, s: (typeof ORG_SECTIONS)[number]): boolean {
  const p = path.length > 1 ? path.replace(/\/+$/, "") : path;
  if (s.href === "/org") return p === "/org";
  return [s.href, ...s.match].some((h) => p === h || p.startsWith(`${h}/`));
}
