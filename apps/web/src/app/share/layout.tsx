import type { Metadata } from "next";

// A shared link is private to whoever holds it: not indexed, and no referrer is sent from it.
export const metadata: Metadata = { title: "Shared audit results", robots: { index: false, follow: false }, referrer: "no-referrer" };
export default function Layout({ children }: { children: React.ReactNode }) { return children; }
