import Link from "next/link";

import { buttonClass } from "@/components/button-class";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-lg p-8 text-center">
      <h1 className="text-2xl font-semibold">Diese Seite gibt es nicht</h1>
      <p className="mt-2 mb-4 text-muted">Prüfen Sie die Adresse oder beginnen Sie in der Übersicht.</p>
      <Link href="/" className={buttonClass({ variant: "primary" })}>
        Zur Übersicht
      </Link>
    </main>
  );
}
