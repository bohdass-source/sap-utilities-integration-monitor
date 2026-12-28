"use client";

import { usePathname } from "next/navigation";
import { type ComponentProps, type ReactNode, useEffect } from "react";

import { FilterBar } from "@/components/filters";
import { type Column, Pager, Table } from "@/components/table";
import { Card, Loaded } from "@/components/ui";
import { type Query, useApi } from "@/lib/api";
import { listQuery } from "@/lib/filter-query";
import { useSession } from "@/lib/session";
import { useUrlState } from "@/lib/url-state";

interface PageOf<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** Remembers the address of a list for the way back from a detail page. */
export function useRememberList(section: string): void {
  const pathname = usePathname();
  const { values } = useUrlState();
  useEffect(() => {
    const text = new URLSearchParams(values).toString();
    sessionStorage.setItem(`list:${section}`, text ? `${pathname}?${text}` : pathname);
  }, [section, pathname, values]);
}

/** Filter bar, sortable table and paging over one endpoint. */
export function List<T extends { id: string | number }>({
  path,
  caption,
  fields,
  searchHint,
  columns,
  defaultSort,
  extraQuery,
  empty,
}: {
  path: string;
  caption: string;
  fields?: ComponentProps<typeof FilterBar>["fields"];
  searchHint?: string;
  columns: Column<T>[];
  defaultSort?: string;
  extraQuery?: Query;
  empty?: ReactNode;
}) {
  const { values } = useUrlState();
  const { me } = useSession();
  const result = useApi<PageOf<T>>(path, { ...listQuery(values, me.now), ...extraQuery });
  return (
    <>
      {fields && <FilterBar fields={fields} searchHint={searchHint} />}
      <Card flush>
        <Loaded result={result}>
          {(data) => (
            <>
              <Table
                caption={caption}
                columns={columns}
                rows={data.items}
                rowKey={(row) => row.id}
                defaultSort={defaultSort}
                empty={empty}
              />
              <Pager page={data.page} pageSize={data.page_size} total={data.total} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
}
