import type { Metadata } from "next";

import { IncidentCase } from "@/features/case-view";

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: decodeURIComponent((await params).id) };
}

export default async function Page({ params }: Props) {
  return <IncidentCase incidentId={decodeURIComponent((await params).id)} />;
}
