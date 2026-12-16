import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { itemsCreate } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { type ItemFields, ItemForm } from "./item-form";
import { itemsScope } from "./items-queries";

type Created = { kind: "created"; id: string } | { kind: "invalid" } | { kind: "not_allowed" };

// A request sent again with its key gets the first answer and creates nothing twice (ADR-0068).
async function create(organizationId: string, key: string, fields: ItemFields): Promise<Created> {
  const description = fields.description === "" ? undefined : fields.description;
  const { data, response } = await itemsCreate({
    path: { organization_id: organizationId },
    body: description === undefined ? { title: fields.title } : { ...fields },
    headers: { "Idempotency-Key": key },
  });
  if (data !== undefined) {
    return { kind: "created", id: data.id };
  }
  switch (response?.status) {
    case 422:
      return { kind: "invalid" };
    case 403:
    case 404:
      return { kind: "not_allowed" };
    default:
      throw new Error("unexpected answer");
  }
}

function NewItem({ organizationId }: { organizationId: string }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  // One key per action: the same one when the submission is sent again unchanged, a new one once
  // a field changed, since the key of another body is refused.
  const [key, setKey] = useState(() => crypto.randomUUID());
  const creation = useMutation({
    mutationFn: (fields: ItemFields) => create(organizationId, key, fields),
    onSuccess: async (result) => {
      if (result.kind === "created") {
        await queryClient.invalidateQueries({ queryKey: itemsScope(organizationId) });
        await navigate({
          to: "/o/$organizationId/items/$itemId",
          params: { organizationId, itemId: result.id },
        });
      }
    },
  });
  const result = creation.data;
  return (
    <>
      <p className="mt-2">
        <Link to="/o/$organizationId/items" params={{ organizationId }}>
          {m.items_back_to_list()}
        </Link>
      </p>
      <ItemForm
        initial={{ title: "", description: "" }}
        submitLabel={m.items_create_submit()}
        pending={creation.isPending}
        onSubmit={(fields) => creation.mutate(fields)}
        onEdit={() => setKey(crypto.randomUUID())}
      >
        {result?.kind === "invalid" && (
          <p role="alert" className="mt-2">
            {m.items_invalid()}
          </p>
        )}
        {result?.kind === "not_allowed" && (
          <p role="alert" className="mt-2">
            {m.items_not_allowed()}
          </p>
        )}
        {creation.isError && (
          <p role="alert" className="mt-2">
            {m.accounts_failed()}
          </p>
        )}
      </ItemForm>
    </>
  );
}

export function NewItemPage() {
  const { organizationId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.items_new_title()}>
      {() => (organizationId === undefined ? null : <NewItem organizationId={organizationId} />)}
    </AccountPageFrame>
  );
}
