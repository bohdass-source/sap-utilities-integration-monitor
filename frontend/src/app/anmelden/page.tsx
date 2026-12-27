import type { Metadata } from "next";
import { Suspense } from "react";

import { LoginForm } from "@/features/login-form";

export const metadata: Metadata = { title: "Anmelden" };

export default function LoginPage() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center p-4">
      <h1 className="text-2xl font-semibold">Integrationsmonitor</h1>
      <p className="mt-1 mb-6 text-muted">
        Überwachung von Marktprozessen in einer Simulation mit fiktiven Unternehmen und Daten.
      </p>
      <Suspense>
        <LoginForm />
      </Suspense>
    </main>
  );
}
