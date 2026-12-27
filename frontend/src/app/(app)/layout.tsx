import { type ReactNode, Suspense } from "react";

import { Shell } from "@/components/shell";
import { Skeleton } from "@/components/ui";
import { SessionProvider } from "@/lib/session";

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Suspense fallback={<Skeleton />}>
        <Shell>{children}</Shell>
      </Suspense>
    </SessionProvider>
  );
}
