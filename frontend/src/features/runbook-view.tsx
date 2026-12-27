"use client";

import { Card, Loaded, PageHeader, TextLink } from "@/components/ui";
import { type Schemas, useApi } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

export function RunbookView({ code }: { code: string }) {
  const result = useApi<Schemas["RunbookOut"]>(`/runbooks/${encodeURIComponent(code)}`);
  return (
    <Loaded result={result}>
      {(runbook) => (
        <article className="max-w-3xl">
          <PageHeader
            title={runbook.title}
            intro={`${runbook.code}, Version ${runbook.version}, gültig ab ${formatDateTime(runbook.valid_from)}`}
          />
          <Card>
            <Part title="Symptom">{runbook.symptom}</Part>
            <Part title="Wann diese Anleitung gilt">{runbook.applies_when}</Part>
            <h2 className="mt-4 mb-1 font-semibold">Prüfschritte</h2>
            <ol className="list-decimal space-y-1 pl-5">
              {runbook.steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            <Part title="Wiederherstellung">{runbook.recovery}</Part>
            <Part title="Eskalation">{runbook.escalation}</Part>
            {runbook.rule_codes.length > 0 && (
              <p className="mt-4 text-muted">
                Passende Störungen:{" "}
                {runbook.rule_codes.map((rule) => (
                  <TextLink key={rule} href={`/stoerungen?code=${rule}`} className="mr-2 font-mono text-xs">
                    {rule}
                  </TextLink>
                ))}
              </p>
            )}
          </Card>
        </article>
      )}
    </Loaded>
  );
}

const Part = ({ title, children }: { title: string; children: string }) => (
  <>
    <h2 className="mt-4 mb-1 font-semibold first:mt-0">{title}</h2>
    <p>{children}</p>
  </>
);
