import { ArrowRightIcon } from "@phosphor-icons/react";

import { Badge } from "@/components/ui";
import * as labels from "@/lib/labels";

const kinds = {
  technical: labels.technicalStatus,
  business: labels.businessStatus,
  outcome: labels.businessOutcome,
  incident: labels.incidentStatus,
  priority: labels.priority,
  deadline: labels.deadlineState,
  freshness: labels.freshness,
  link: labels.linkState,
  read: labels.readOutcome,
};

export function Status({ kind, code }: { kind: keyof typeof kinds; code: string | null | undefined }) {
  return <Badge label={labels.lookup(kinds[kind], code)} />;
}

export function Direction({ from, to }: { from: string | null; to: string | null }) {
  if (!from || !to) return <span className="text-muted">Unbekannt</span>;
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap" title={`${labels.marketRoles[from] ?? from} an ${labels.marketRoles[to] ?? to}`}>
      {from}
      <ArrowRightIcon size={12} weight="bold" aria-label="an" />
      {to}
    </span>
  );
}
