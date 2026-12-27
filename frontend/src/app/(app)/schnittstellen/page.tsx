import type { Metadata } from "next";

import { Interfaces } from "@/features/interfaces";

export const metadata: Metadata = { title: "Schnittstellen" };

export default function Page() {
  return <Interfaces />;
}
