"use client";

import { CaretDownIcon, CaretUpDownIcon, CaretUpIcon } from "@phosphor-icons/react";
import { type ReactNode, useEffect } from "react";

import { Button, Empty } from "@/components/ui";
import { formatNumber } from "@/lib/format";
import { useUrlState } from "@/lib/url-state";

export interface Column<T> {
  header: string;
  cell: (row: T) => ReactNode;
  sort?: string;
  align?: "right";
}

/** A real table inside a scroll area that can be reached with the keyboard on narrow screens. */
export function Table<T>({
  caption,
  columns,
  rows,
  rowKey,
  defaultSort,
  empty,
}: {
  caption: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
  defaultSort?: string;
  empty?: ReactNode;
}) {
  const { values, set } = useUrlState();
  const sort = values.sort ?? defaultSort;
  const direction = values.direction ?? "desc";
  if (rows.length === 0) {
    return <>{empty ?? <Empty title="Keine Daten für diese Auswahl">Ändern Sie die Filter.</Empty>}</>;
  }
  return (
    <div role="region" aria-label={caption} tabIndex={0} className="overflow-x-auto">
      <table className="w-full border-collapse text-left">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-y border-line bg-raised text-xs text-muted">
            {columns.map((column) => {
              const active = column.sort !== undefined && column.sort === sort;
              const Caret = active ? (direction === "asc" ? CaretUpIcon : CaretDownIcon) : CaretUpDownIcon;
              return (
                <th
                  key={column.header}
                  scope="col"
                  aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : undefined}
                  className={`px-3 py-2 font-medium whitespace-nowrap ${column.align === "right" ? "text-right" : ""}`}
                >
                  {column.sort ? (
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 hover:text-ink"
                      onClick={() =>
                        set({
                          sort: column.sort,
                          direction: active && direction === "desc" ? "asc" : "desc",
                          page: null,
                        })
                      }
                    >
                      {column.header}
                      <Caret aria-hidden size={12} />
                    </button>
                  ) : (
                    column.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className="border-b border-line align-top last:border-b-0 hover:bg-page">
              {columns.map((column) => (
                <td
                  key={column.header}
                  className={`px-3 py-2 ${column.align === "right" ? "text-right tabular-nums" : ""}`}
                >
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Pager({ page, pageSize, total }: { page: number; pageSize: number; total: number }) {
  const { set } = useUrlState();
  const last = Math.max(1, Math.ceil(total / pageSize));
  // The list became shorter than the page in the address.
  useEffect(() => {
    if (page > last) set({ page: last });
  }, [page, last, set]);
  if (total === 0) return null;
  const from = (page - 1) * pageSize + 1;
  return (
    <nav
      aria-label="Seiten"
      className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2"
    >
      <p className="text-xs text-muted" data-testid="total">
        {formatNumber(from)} bis {formatNumber(Math.min(page * pageSize, total))} von {formatNumber(total)}
      </p>
      {last > 1 && (
        <div className="flex items-center gap-2">
          <Button size="small" disabled={page <= 1} onClick={() => set({ page: page - 1 })}>
            Zurück
          </Button>
          <span className="text-xs text-muted">
            Seite {formatNumber(page)} von {formatNumber(last)}
          </span>
          <Button size="small" disabled={page >= last} onClick={() => set({ page: page + 1 })}>
            Weiter
          </Button>
        </div>
      )}
    </nav>
  );
}
