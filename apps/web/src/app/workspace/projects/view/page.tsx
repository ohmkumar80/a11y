"use client";

import NextLink from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { ProjectView } from "@/components/projects/ProjectView";
import type { User } from "@/lib/api";

function Content({ user }: { user: User }) {
  const id = useSearchParams().get("id");
  return id ? <ProjectView id={id} user={user} /> : (
    <Page title="Project"><p>No project was chosen. <NextLink href="/workspace/projects" className="underline">Go to your projects</NextLink>.</p></Page>
  );
}

export default function ProjectPage() {
  return (
    <RequireAuth>
      {(user) => <Suspense><Content user={user} /></Suspense>}
    </RequireAuth>
  );
}
