import type { Metadata } from "next";

import { DeadlineList } from "@/features/lists";

export const metadata: Metadata = { title: "Fristen & SLA" };

export default function Page() {
  return <DeadlineList />;
}
