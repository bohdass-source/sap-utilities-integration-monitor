import type { Metadata } from "next";

import { Users } from "@/features/users";

export const metadata: Metadata = { title: "Benutzerverwaltung" };

export default function Page() {
  return <Users />;
}
