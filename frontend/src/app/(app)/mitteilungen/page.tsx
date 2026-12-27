import type { Metadata } from "next";

import { Notifications } from "@/features/lists";

export const metadata: Metadata = { title: "Mitteilungen" };

export default function Page() {
  return <Notifications />;
}
