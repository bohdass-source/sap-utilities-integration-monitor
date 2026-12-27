import type { Metadata } from "next";

import { Analysis } from "@/features/analysis";

export const metadata: Metadata = { title: "Fehleranalyse" };

export default function Page() {
  return <Analysis />;
}
