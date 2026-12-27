import type { Metadata } from "next";

import { Overview } from "@/features/overview";

export const metadata: Metadata = { title: "Übersicht" };

export default function Page() {
  return <Overview />;
}
