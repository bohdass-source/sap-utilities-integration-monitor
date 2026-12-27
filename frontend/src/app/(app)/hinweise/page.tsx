import type { Metadata } from "next";

import { About } from "@/features/about";

export const metadata: Metadata = { title: "Hinweise und Datenschutz" };

export default function Page() {
  return <About />;
}
