import type { Metadata } from "next";

import { RunbookView } from "@/features/runbook-view";

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: (await params).id };
}

export default async function Page({ params }: Props) {
  return <RunbookView code={decodeURIComponent((await params).id)} />;
}
