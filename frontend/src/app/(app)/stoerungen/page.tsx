import type { Metadata } from "next";

import { IncidentList } from "@/features/lists";

export const metadata: Metadata = { title: "Störungsmanagement" };

export default function Page() {
  return <IncidentList />;
}
