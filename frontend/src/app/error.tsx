"use client";

import { Button } from "@/components/ui";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="mx-auto max-w-lg p-8 text-center">
      <h1 className="text-2xl font-semibold">Die Ansicht konnte nicht geladen werden</h1>
      <p className="mt-2 mb-4 text-muted">Ihre Daten sind unverändert. Laden Sie die Ansicht erneut.</p>
      <Button variant="primary" onClick={reset}>
        Erneut laden
      </Button>
    </main>
  );
}
