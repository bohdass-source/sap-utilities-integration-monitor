import type { Metadata } from "next";

import { AuditLog } from "@/features/audit-log";

export const metadata: Metadata = { title: "Audit-Protokoll" };

export default function Page() {
  return <AuditLog />;
}
