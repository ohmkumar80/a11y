import { Section } from "./shared";

/** Tabs whose content arrives in a later stage say so, instead of being left out (the tab bar is the same on every project). */
export function ComingSoon({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <Section id={id} title={title}>
      <p className="a11y-note max-w-2xl">{children}</p>
    </Section>
  );
}
