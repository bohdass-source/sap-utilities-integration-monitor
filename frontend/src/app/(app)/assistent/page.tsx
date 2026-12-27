import type { Metadata } from "next";

import { Assistant } from "@/features/assistant";

export const metadata: Metadata = { title: "KI-Assistent" };

export default function Page() {
  return <Assistant />;
}
