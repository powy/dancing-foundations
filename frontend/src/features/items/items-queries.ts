import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";
import { type ItemPage, type ItemResponse, type ItemSort, itemsGet, itemsList } from "@/lib/api";

// Every query about the items of an organization starts with this scope, so one invalidation
// reaches the lists and the details alike.
export const itemsScope = (organizationId: string) => ["items", organizationId] as const;

// What reading a page came to: a refusal is a value, a failure is thrown (ADR-0091).
export type PageRead =
  | { kind: "page"; page: ItemPage }
  | { kind: "not_found" }
  | { kind: "not_allowed" };

async function readPage(
  organizationId: string,
  sort: ItemSort,
  cursor: string | undefined,
): Promise<PageRead> {
  const { data, response } = await itemsList({
    path: { organization_id: organizationId },
    query: cursor === undefined ? { sort } : { sort, cursor },
  });
  if (data !== undefined) {
    return { kind: "page", page: data };
  }
  if (response?.status === 404) {
    return { kind: "not_found" };
  }
  if (response?.status === 403) {
    return { kind: "not_allowed" };
  }
  throw new Error("unexpected answer");
}

export const itemsListOptions = (organizationId: string, sort: ItemSort) =>
  infiniteQueryOptions({
    queryKey: [...itemsScope(organizationId), "list", sort],
    queryFn: ({ pageParam }) => readPage(organizationId, sort, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.kind === "page" ? (last.page.next_cursor ?? undefined) : undefined,
  });

// What reading the item came to: an item that is not there is a value (ADR-0091).
export type ItemRead = { kind: "item"; item: ItemResponse } | { kind: "not_found" };

async function readItem(organizationId: string, itemId: string): Promise<ItemRead> {
  const { data, response } = await itemsGet({
    path: { organization_id: organizationId, item_id: itemId },
  });
  if (data !== undefined) {
    return { kind: "item", item: data };
  }
  // A caller who may not see items is told what a non-member is: nothing is there.
  if (response?.status === 404 || response?.status === 403) {
    return { kind: "not_found" };
  }
  throw new Error("unexpected answer");
}

export const itemOptions = (organizationId: string, itemId: string) =>
  queryOptions({
    queryKey: [...itemsScope(organizationId), "item", itemId],
    queryFn: () => readItem(organizationId, itemId),
  });
