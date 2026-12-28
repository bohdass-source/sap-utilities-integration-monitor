"use client";

import { Status } from "@/components/status";
import { Card, Loaded, PageHeader, TextLink } from "@/components/ui";
import { BackLink } from "@/features/case-view";
import { ObservationFacts } from "@/features/timeline";
import { type Schemas, useApi } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

export function MessageView({ messageId }: { messageId: string }) {
  const result = useApi<Schemas["MessageDetail"]>(`/messages/${encodeURIComponent(messageId)}`);
  return (
    <>
      <BackLink section="/nachrichten" text="Zurück zum Nachrichtenmonitor" />
      <Loaded result={result}>
        {({ message, observations }) => (
          <>
            <PageHeader
              title={<span className="font-mono text-xl">{message.message_id}</span>}
              intro={
                message.process_id ? (
                  <>
                    {message.step_label} im Vorgang{" "}
                    <TextLink href={`/prozesse/${message.process_id}`}>{message.process_id}</TextLink>
                  </>
                ) : (
                  `${message.step_label}, keinem Vorgang zugeordnet`
                )
              }
            >
              <Status kind="technical" code={message.technical_status} />
              <Status kind="outcome" code={message.business_outcome} />
            </PageHeader>
            <p className="mb-3 text-muted">
              {observations.length === 1
                ? "Diese Nachricht wurde einmal beobachtet."
                : `Diese Nachricht wurde ${observations.length} Mal mit unterschiedlichem Stand beobachtet.`}
            </p>
            <div className="space-y-4">
              {observations.map((item) => (
                <Card key={item.id} title={formatDateTime(item.occurred_at)}>
                  {item.error && <p className="mb-2 text-critical">{item.error}</p>}
                  <ObservationFacts item={item} />
                </Card>
              ))}
            </div>
          </>
        )}
      </Loaded>
    </>
  );
}
