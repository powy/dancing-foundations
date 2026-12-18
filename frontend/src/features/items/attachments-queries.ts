import { queryOptions } from "@tanstack/react-query";
import { type ItemAttachmentResponse, itemsListAttachments } from "@/lib/api";
import { itemsScope } from "./items-queries";

// What reading the attachments came to: an item that is not there is a value (ADR-0091).
export type AttachmentsRead =
  | { kind: "attachments"; attachments: ItemAttachmentResponse[] }
  | { kind: "not_found" };

async function readAttachments(organizationId: string, itemId: string): Promise<AttachmentsRead> {
  const { data, response } = await itemsListAttachments({
    path: { organization_id: organizationId, item_id: itemId },
  });
  if (data !== undefined) {
    return { kind: "attachments", attachments: data.attachments };
  }
  if (response?.status === 404 || response?.status === 403) {
    return { kind: "not_found" };
  }
  throw new Error("unexpected answer");
}

// Under the items' scope, so the invalidation of a deleted item reaches it too.
export const attachmentsOptions = (organizationId: string, itemId: string) =>
  queryOptions({
    queryKey: [...itemsScope(organizationId), "attachments", itemId],
    queryFn: () => readAttachments(organizationId, itemId),
  });
