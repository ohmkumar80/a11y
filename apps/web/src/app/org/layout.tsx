import type { Metadata } from "next";
import { SettingsShell } from "@/components/org/SettingsShell";
export const metadata: Metadata = { title: "Organisation" };
export default function Layout({ children }: { children: React.ReactNode }) { return <SettingsShell>{children}</SettingsShell>; }
