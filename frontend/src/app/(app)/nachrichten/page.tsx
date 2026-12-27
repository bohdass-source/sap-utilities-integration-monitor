import type { Metadata } from "next";

import { MessageList } from "@/features/lists";

export const metadata: Metadata = { title: "Nachrichtenmonitor" };

export default function Page() {
  return <MessageList />;
}
