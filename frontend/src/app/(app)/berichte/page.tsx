import type { Metadata } from "next";

import { Reports } from "@/features/reports";

export const metadata: Metadata = { title: "Berichte" };

export default function Page() {
  return <Reports />;
}
