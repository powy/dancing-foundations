import { useInfiniteQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { Button } from "@/components/ui/button";
import type { ItemSort } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { itemsListOptions } from "./items-queries";

function sortName(sort: ItemSort): string {
  switch (sort) {
    case "-created_at":
      return m.items_sort_newest();
    case "created_at":
      return m.items_sort_oldest();
    case "title,-created_at":
      return m.items_sort_title();
  }
}

const SORTS: ItemSort[] = ["-created_at", "created_at", "title,-created_at"];

function Items({ organizationId }: { organizationId: string }) {
  const [sort, setSort] = useState<ItemSort>("-created_at");
  const reading = useInfiniteQuery(itemsListOptions(organizationId, sort));
  if (reading.isPending) {
    return <p className="mt-4">{m.accounts_loading()}</p>;
  }
  if (reading.isError) {
    return (
      <p role="alert" className="mt-4">
        {m.accounts_failed()}
      </p>
    );
  }
  const first = reading.data.pages[0];
  if (first?.kind === "not_found") {
    return (
      <p role="alert" className="mt-4">
        {m.organization_not_found()}
      </p>
    );
  }
  if (first?.kind === "not_allowed") {
    return (
      <p role="alert" className="mt-4">
        {m.items_not_allowed()}
      </p>
    );
  }
  const items = reading.data.pages.flatMap((page) => (page.kind === "page" ? page.page.items : []));
  return (
    <>
      <div className="mt-4 flex flex-col gap-1">
        <label htmlFor="items-sort" className="text-sm font-medium">
          {m.items_sort_label()}
        </label>
        <select
          id="items-sort"
          className="h-9 rounded-md border border-neutral-300 px-3"
          value={sort}
          onChange={(event) => setSort(SORTS.find((s) => s === event.target.value) ?? sort)}
        >
          {SORTS.map((option) => (
            <option key={option} value={option}>
              {sortName(option)}
            </option>
          ))}
        </select>
      </div>
      {items.length === 0 ? (
        <p className="mt-4">{m.items_empty()}</p>
      ) : (
        <ul className="mt-4 space-y-2">
          {items.map((item) => (
            <li key={item.id}>
              <Link
                to="/o/$organizationId/items/$itemId"
                params={{ organizationId, itemId: item.id }}
              >
                {item.title}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {reading.hasNextPage && (
        <Button
          type="button"
          variant="outline"
          className="mt-4"
          disabled={reading.isFetchingNextPage}
          onClick={() => void reading.fetchNextPage()}
        >
          {m.items_load_more()}
        </Button>
      )}
    </>
  );
}

export function ItemsListPage() {
  const { organizationId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.items_title()}>
      {() =>
        organizationId === undefined ? null : (
          <>
            <p className="mt-2">
              <Link to="/o/$organizationId/items/new" params={{ organizationId }}>
                {m.items_new_link()}
              </Link>
            </p>
            <Items organizationId={organizationId} />
          </>
        )
      }
    </AccountPageFrame>
  );
}
