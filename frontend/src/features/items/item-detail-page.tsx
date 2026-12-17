import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { Button } from "@/components/ui/button";
import { type ItemResponse, itemsDelete, itemsUpdate } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { getLocale } from "@/lib/paraglide/runtime";
import { AttachmentsSection } from "./attachments-section";
import { type ItemFields, ItemForm } from "./item-form";
import { itemOptions, itemsScope } from "./items-queries";

type Saved =
  | { kind: "saved"; item: ItemResponse }
  | { kind: "invalid" }
  | { kind: "not_allowed" }
  | { kind: "gone" }
  | { kind: "changed_elsewhere" };

// The version the form displayed goes back in `If-Match`, not the one a cache holds now (ADR-0067).
// An emptied description is a `null`, which clears it (ADR-0062).
async function save(
  item: ItemResponse,
  organizationId: string,
  fields: ItemFields,
): Promise<Saved> {
  const { data, response } = await itemsUpdate({
    path: { organization_id: organizationId, item_id: item.id },
    body: {
      title: fields.title,
      description: fields.description === "" ? null : fields.description,
    },
    headers: { "If-Match": `"${item.version}"` },
  });
  if (data !== undefined) {
    return { kind: "saved", item: data };
  }
  switch (response?.status) {
    case 422:
      return { kind: "invalid" };
    case 403:
      return { kind: "not_allowed" };
    case 404:
      return { kind: "gone" };
    case 412:
      return { kind: "changed_elsewhere" };
    default:
      throw new Error("unexpected answer");
  }
}

type Deleted = { kind: "deleted" } | { kind: "not_allowed" } | { kind: "changed_elsewhere" };

async function remove(item: ItemResponse, organizationId: string): Promise<Deleted> {
  const { response } = await itemsDelete({
    path: { organization_id: organizationId, item_id: item.id },
    headers: { "If-Match": `"${item.version}"` },
  });
  switch (response?.status) {
    case 204:
    // Already deleted by someone else: the aim is reached.
    case 404:
      return { kind: "deleted" };
    case 403:
      return { kind: "not_allowed" };
    case 412:
      return { kind: "changed_elsewhere" };
    default:
      throw new Error("unexpected answer");
  }
}

function formatInstant(instant: string): string {
  return new Intl.DateTimeFormat(getLocale(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(instant),
  );
}

function Editor({
  organizationId,
  item,
  onReload,
}: {
  organizationId: string;
  item: ItemResponse;
  onReload: () => Promise<void>;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  const change = useMutation({
    mutationFn: (fields: ItemFields) => save(item, organizationId, fields),
    onSuccess: async (result) => {
      if (result.kind === "saved") {
        queryClient.setQueryData(itemOptions(organizationId, item.id).queryKey, {
          kind: "item",
          item: result.item,
        });
        await queryClient.invalidateQueries({ queryKey: itemsScope(organizationId) });
      }
    },
  });
  const deletion = useMutation({
    mutationFn: () => remove(item, organizationId),
    onSuccess: async (result) => {
      if (result.kind === "deleted") {
        await queryClient.invalidateQueries({ queryKey: itemsScope(organizationId) });
        await navigate({ to: "/o/$organizationId/items", params: { organizationId } });
      }
    },
  });
  const result = change.data;
  const deleted = deletion.data;
  const changedElsewhere =
    result?.kind === "changed_elsewhere" || deleted?.kind === "changed_elsewhere";
  return (
    <>
      <p className="mt-2 text-sm text-muted-foreground">
        {m.items_updated_at({ instant: formatInstant(item.updated_at) })}
      </p>
      <ItemForm
        initial={{ title: item.title, description: item.description ?? "" }}
        submitLabel={m.items_save_submit()}
        pending={change.isPending}
        onSubmit={(fields) => change.mutate(fields)}
      >
        {result?.kind === "saved" && (
          <p role="status" className="mt-2">
            {m.items_saved()}
          </p>
        )}
        {result?.kind === "invalid" && (
          <p role="alert" className="mt-2">
            {m.items_invalid()}
          </p>
        )}
        {(result?.kind === "not_allowed" || deleted?.kind === "not_allowed") && (
          <p role="alert" className="mt-2">
            {m.items_not_allowed()}
          </p>
        )}
        {result?.kind === "gone" && (
          <p role="alert" className="mt-2">
            {m.items_not_found()}
          </p>
        )}
        {changedElsewhere && (
          <p role="alert" className="mt-2">
            {m.items_changed_elsewhere()}{" "}
            <Button type="button" variant="outline" size="sm" onClick={() => void onReload()}>
              {m.items_reload()}
            </Button>
          </p>
        )}
        {(change.isError || deletion.isError) && (
          <p role="alert" className="mt-2">
            {m.accounts_failed()}
          </p>
        )}
      </ItemForm>
      {confirming ? (
        <p className="mt-6">
          {m.items_delete_confirm()}{" "}
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={deletion.isPending}
            onClick={() => deletion.mutate()}
          >
            {m.items_delete_confirm_submit()}
          </Button>{" "}
          <Button type="button" variant="outline" size="sm" onClick={() => setConfirming(false)}>
            {m.items_delete_cancel()}
          </Button>
        </p>
      ) : (
        <Button
          type="button"
          variant="outline"
          className="mt-6"
          onClick={() => setConfirming(true)}
        >
          {m.items_delete()}
        </Button>
      )}
    </>
  );
}

function Detail({ organizationId, itemId }: { organizationId: string; itemId: string }) {
  const queryClient = useQueryClient();
  const reading = useQuery(itemOptions(organizationId, itemId));
  const [reloads, setReloads] = useState(0);
  const back = (
    <p className="mt-2">
      <Link to="/o/$organizationId/items" params={{ organizationId }}>
        {m.items_back_to_list()}
      </Link>
    </p>
  );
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
  if (reading.data.kind === "not_found") {
    return (
      <>
        {back}
        <p role="alert" className="mt-4">
          {m.items_not_found()}
        </p>
      </>
    );
  }
  return (
    <>
      {back}
      {/* Keyed by the number of reloads, so the fields show what the page was reloaded with. */}
      <Editor
        key={reloads}
        organizationId={organizationId}
        item={reading.data.item}
        onReload={async () => {
          await queryClient.refetchQueries({
            queryKey: itemOptions(organizationId, itemId).queryKey,
          });
          setReloads((count) => count + 1);
        }}
      />
      <AttachmentsSection organizationId={organizationId} itemId={itemId} />
    </>
  );
}

export function ItemDetailPage() {
  const { organizationId, itemId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.items_detail_title()}>
      {() =>
        organizationId === undefined || itemId === undefined ? null : (
          <Detail organizationId={organizationId} itemId={itemId} />
        )
      }
    </AccountPageFrame>
  );
}
