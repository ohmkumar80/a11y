"use client";

import { Button, notify } from "@a11y/ui";

interface Q { type: string; question: string; options: string[]; answer: string; explanation: string }
interface Match { code: string; title: string; reason: string; confidence: string }

async function copy(text: string) {
  try { await navigator.clipboard.writeText(text); notify({ title: "Copied", kind: "success" }); }
  catch { notify({ title: "Could not copy. Select the text and copy it.", kind: "error" }); }
}

export function outputAsText(tool: string, o: Record<string, unknown>): string {
  if (tool === "promptly") return `${o.prompt}\n\nTips:\n${((o.notes as string[]) ?? []).map((n) => `- ${n}`).join("\n")}`;
  if (tool === "assessments") {
    const qs = (o.questions as Q[]) ?? [];
    return `${o.title}\n\n${qs.map((q, i) => `${i + 1}. ${q.question}\n${q.options.map((x, j) => `   ${"ABCDE"[j]}. ${x}`).join("\n")}${q.options.length ? "\n" : ""}   Answer: ${q.answer}${q.explanation ? `\n   Why: ${q.explanation}` : ""}`).join("\n\n")}`;
  }
  if (tool === "standards") return ((o.matches as Match[]) ?? []).map((m) => `${m.code}: ${m.title}\n   ${m.reason} (${m.confidence} confidence)`).join("\n\n");
  return String(o.text ?? "");
}

/** What a tool made. Plain text only: nothing the AI wrote is ever rendered as HTML. */
export function ToolOutput({ tool, output }: { tool: string; output: Record<string, unknown> }) {
  const text = outputAsText(tool, output);
  return (
    <div className="flex flex-col gap-4">
      {tool === "assessments" && (
        <>
          <h3 className="text-lg font-bold">{String(output.title)}</h3>
          {Number(output.dropped) > 0 && <p className="text-sm">{String(output.dropped)} question{Number(output.dropped) === 1 ? " was" : "s were"} left out because {Number(output.dropped) === 1 ? "it" : "they"} did not pass our checks.</p>}
          <ol className="m-0 flex list-decimal flex-col gap-5 pl-6">
            {((output.questions as Q[]) ?? []).map((q, i) => (
              <li key={i} className="flex flex-col gap-1">
                <p className="m-0 font-semibold">{q.question}</p>
                {q.options.length > 0 && <ol className="m-0 list-[upper-alpha] pl-6">{q.options.map((x) => <li key={x}>{x}</li>)}</ol>}
                <p className="m-0"><strong>Answer:</strong> {q.answer}</p>
                {q.explanation && <p className="m-0 text-fg-muted">{q.explanation}</p>}
              </li>
            ))}
          </ol>
          <p className="text-sm font-semibold">{String(output.note)}</p>
        </>
      )}
      {tool === "standards" && (
        <>
          <p className={`font-semibold ${output.verified ? "" : "text-danger"}`}><span aria-hidden="true">{output.verified ? "✓ " : "⚠ "}</span>{String(output.note)}</p>
          {((output.matches as Match[]) ?? []).length === 0 ? <p>No matching standards were found.</p> : (
            <ul className="m-0 flex list-none flex-col gap-3 p-0">
              {((output.matches as Match[]) ?? []).map((m) => (
                <li key={m.code} className="rounded-md border border-border p-3">
                  <p className="m-0 font-bold">{m.code}{m.title ? `: ${m.title}` : ""}</p>
                  <p className="m-0">{m.reason}</p>
                  <p className="m-0 text-sm text-fg-muted">Confidence: {m.confidence}{output.verified ? "" : ". Code not checked."}</p>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {tool === "promptly" && (
        <>
          <p className="m-0 whitespace-pre-wrap rounded-md border border-border bg-bg-subtle p-3">{String(output.prompt)}</p>
          {((output.notes as string[]) ?? []).length > 0 && <ul className="m-0 pl-6">{((output.notes as string[]) ?? []).map((n) => <li key={n}>{n}</li>)}</ul>}
        </>
      )}
      {tool === "accessibility" && (output.decorative
        ? <p className="font-semibold">This picture looks decorative. Give it empty alternative text (alt=&quot;&quot;) so screen readers skip it.</p>
        : <><p className="m-0 rounded-md border border-border bg-bg-subtle p-3">{String(output.text)}</p><p className="m-0 text-sm text-fg-muted">{String(output.text).length} characters. Check it describes the picture for this page.</p></>)}
      {!["assessments", "standards", "promptly", "accessibility"].includes(tool) && (
        <div className="whitespace-pre-wrap rounded-md border border-border bg-bg-subtle p-3">{text}</div>
      )}
      {!(tool === "accessibility" && output.decorative) && <div><Button variant="secondary" onPress={() => void copy(tool === "accessibility" ? String(output.text) : text)}>Copy to clipboard</Button></div>}
    </div>
  );
}
