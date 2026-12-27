import type { Metadata } from "next";

import { ProcessList } from "@/features/lists";

export const metadata: Metadata = { title: "Prozessmonitor" };

export default function Page() {
  return <ProcessList />;
}
