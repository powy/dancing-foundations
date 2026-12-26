import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { Button } from "@/components/ui/button";
import {
  client,
  filesCompleteUpload,
  filesStartUpload,
  type ItemAttachmentResponse,
  itemsAttachFile,
  itemsDeleteAttachment,
  sendBytes,
} from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { getLocale } from "@/lib/paraglide/runtime";
import { attachmentsOptions } from "./attachments-queries";

// The use the API gives its limits and types to (ADR-0058); the name is the server's.
const ATTACHMENT_POLICY = "item_attachment";
const OCTET_STREAM = "application/octet-stream";

type Attached =
  | { kind: "attached" }
  | { kind: "too_large" }
  | { kind: "type_refused" }
  | { kind: "limit_reached" }
  | { kind: "storage_quota_reached" }
  | { kind: "not_allowed" }
  | { kind: "gone" };

function refusalOf(status: number | undefined, code: string | undefined): Attached {
  // The organization's files weigh as much as they may: told when the file is announced, or once
  // its bytes are in when they weigh more than announced (ADR-0055).
  if (status === 409 && code === "storage_quota_reached") {
    return { kind: "storage_quota_reached" };
  }
  switch (status) {
    case 413:
      return { kind: "too_large" };
    case 415:
      return { kind: "type_refused" };
    case 403:
      return { kind: "not_allowed" };
    case 404:
      return { kind: "gone" };
    default:
      throw new Error("unexpected answer");
  }
}

// The upload protocol of ADR-0058, which is the same in both modes: announce the file, send its
// bytes to the address the API gave with the method and headers it gave, say the upload is over,
// then attach the ready file. The page never knows which mode a use has. The bytes go through the
// client, which adds the request identifier and the CSRF proof; the generated function for them
// checks a body as a string.
async function attach(organizationId: string, itemId: string, file: File): Promise<Attached> {
  const started = await filesStartUpload({
    path: { organization_id: organizationId },
    body: {
      policy: ATTACHMENT_POLICY,
      name: file.name,
      size_bytes: file.size,
      type: file.type === "" ? OCTET_STREAM : file.type,
    },
  });
  if (started.data === undefined) {
    return refusalOf(started.response?.status, started.error?.code);
  }
  const { file_id: fileId, upload_url: address, headers } = started.data;
  const sent = await sendBytes(address, headers, file);
  // A direct upload answers `204`, the API's own `200`.
  if (sent.status !== 200 && sent.status !== 204) {
    return refusalOf(sent.status, sent.code);
  }
  const completed = await filesCompleteUpload({
    path: { organization_id: organizationId, file_id: fileId },
  });
  if (completed.data === undefined) {
    return refusalOf(completed.response?.status, completed.error?.code);
  }
  const linked = await itemsAttachFile({
    path: { organization_id: organizationId, item_id: itemId },
    body: { file_id: fileId },
  });
  if (linked.data !== undefined) {
    return { kind: "attached" };
  }
  // The item already carries as many files as the API allows; the file stays unattached and the
  // cleanup removes it later (ADR-0059).
  if (linked.response?.status === 409 && linked.error?.code === "attachment_limit_reached") {
    return { kind: "limit_reached" };
  }
  return refusalOf(linked.response?.status, linked.error?.code);
}

async function remove(
  organizationId: string,
  itemId: string,
  attachmentId: string,
): Promise<"removed" | "not_allowed"> {
  const { response } = await itemsDeleteAttachment({
    path: { organization_id: organizationId, item_id: itemId, attachment_id: attachmentId },
  });
  switch (response?.status) {
    case 204:
    // Already removed by someone else: the aim is reached.
    case 404:
      return "removed";
    case 403:
      return "not_allowed";
    default:
      throw new Error("unexpected answer");
  }
}

// The download is read as a blob and handed to the browser as a file to save: the bytes are
// never shown in the page (ADR-0055).
async function download(
  organizationId: string,
  itemId: string,
  attachment: ItemAttachmentResponse,
): Promise<void> {
  const { data } = await client.get({
    url: "/api/orgs/{organization_id}/items/{item_id}/attachments/{attachment_id}/content",
    path: { organization_id: organizationId, item_id: itemId, attachment_id: attachment.id },
    parseAs: "blob",
  });
  if (!(data instanceof Blob)) {
    throw new Error("unexpected answer");
  }
  const address = URL.createObjectURL(data);
  const link = document.createElement("a");
  link.href = address;
  link.download = attachment.name;
  link.click();
  // Some browsers start the save after the click returns.
  setTimeout(() => URL.revokeObjectURL(address), 10_000);
}

function formatSize(bytes: number): string {
  // `Intl`'s units are decimal.
  const [unit, amount] =
    bytes >= 1_000_000
      ? (["megabyte", bytes / 1_000_000] as const)
      : (["kilobyte", bytes / 1000] as const);
  return new Intl.NumberFormat(getLocale(), {
    style: "unit",
    unit,
    maximumFractionDigits: 1,
  }).format(amount);
}

export function AttachmentsSection({
  organizationId,
  itemId,
}: {
  organizationId: string;
  itemId: string;
}) {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const reading = useQuery(attachmentsOptions(organizationId, itemId));
  const refresh = () =>
    queryClient.invalidateQueries({
      queryKey: attachmentsOptions(organizationId, itemId).queryKey,
    });
  const adding = useMutation({
    mutationFn: (file: File) => attach(organizationId, itemId, file),
    onSuccess: async () => {
      if (input.current !== null) {
        input.current.value = "";
      }
      await refresh();
    },
  });
  const removing = useMutation({
    mutationFn: (attachmentId: string) => remove(organizationId, itemId, attachmentId),
    onSuccess: refresh,
  });
  const saving = useMutation({
    mutationFn: (attachment: ItemAttachmentResponse) =>
      download(organizationId, itemId, attachment),
  });
  const outcome = adding.data?.kind;
  return (
    <section className="mt-8" aria-labelledby="attachments-title">
      <h2 id="attachments-title" className="text-lg font-semibold">
        {m.items_attachments_title()}
      </h2>
      {reading.isPending && <p className="mt-2">{m.accounts_loading()}</p>}
      {reading.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      {reading.data?.kind === "attachments" &&
        (reading.data.attachments.length === 0 ? (
          <p className="mt-2 text-sm text-muted-foreground">{m.items_attachments_empty()}</p>
        ) : (
          <ul className="mt-2">
            {reading.data.attachments.map((attachment) => (
              <li key={attachment.id} className="mt-1">
                <span>{attachment.name}</span>{" "}
                <span className="text-sm text-muted-foreground">
                  {formatSize(attachment.size_bytes)}
                </span>{" "}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={saving.isPending}
                  aria-label={m.items_attachment_download_label({ name: attachment.name })}
                  onClick={() => saving.mutate(attachment)}
                >
                  {m.items_attachment_download()}
                </Button>{" "}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={removing.isPending}
                  aria-label={m.items_attachment_remove_label({ name: attachment.name })}
                  onClick={() => removing.mutate(attachment.id)}
                >
                  {m.items_attachment_remove()}
                </Button>
              </li>
            ))}
          </ul>
        ))}
      <p className="mt-3">
        <label htmlFor="attachment-file">{m.items_attachment_add_label()}</label>{" "}
        <input
          id="attachment-file"
          ref={input}
          type="file"
          disabled={adding.isPending}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file !== undefined) {
              adding.mutate(file);
            }
          }}
        />
      </p>
      {adding.isPending && (
        <p role="status" className="mt-2">
          {m.items_attachment_adding()}
        </p>
      )}
      {outcome === "attached" && (
        <p role="status" className="mt-2">
          {m.items_attachment_added()}
        </p>
      )}
      {outcome === "too_large" && (
        <p role="alert" className="mt-2">
          {m.items_attachment_too_large()}
        </p>
      )}
      {outcome === "type_refused" && (
        <p role="alert" className="mt-2">
          {m.items_attachment_type_refused()}
        </p>
      )}
      {outcome === "limit_reached" && (
        <p role="alert" className="mt-2">
          {m.items_attachment_limit_reached()}
        </p>
      )}
      {outcome === "storage_quota_reached" && (
        <p role="alert" className="mt-2">
          {m.items_attachment_storage_quota_reached()}
        </p>
      )}
      {(outcome === "not_allowed" || removing.data === "not_allowed") && (
        <p role="alert" className="mt-2">
          {m.items_not_allowed()}
        </p>
      )}
      {outcome === "gone" && (
        <p role="alert" className="mt-2">
          {m.items_not_found()}
        </p>
      )}
      {(adding.isError || removing.isError || saving.isError) && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </section>
  );
}
