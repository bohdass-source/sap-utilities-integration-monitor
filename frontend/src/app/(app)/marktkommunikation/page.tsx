import type { Metadata } from "next";

import { MarketCommunication } from "@/features/market";

export const metadata: Metadata = { title: "Marktkommunikation" };

export default function Page() {
  return <MarketCommunication />;
}
