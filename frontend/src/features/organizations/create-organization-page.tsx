import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { organizationCreate } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

// What creating came to; a refusal is a value, a failure is thrown (ADR-0091).
type Created = { kind: "created"; organizationId: string } | { kind: "invalid_name" };

async function create(name: string): Promise<Created> {
  // The generated client refuses an empty name before sending it; the server decides the rest.
  if (name === "") {
    return { kind: "invalid_name" };
  }
  const { data, response } = await organizationCreate({ body: { name } });
  if (data !== undefined) {
    return { kind: "created", organizationId: data.id };
  }
  if (response?.status === 422) {
    return { kind: "invalid_name" };
  }
  throw new Error("unexpected answer");
}

function CreateOrganizationForm() {
  const [name, setName] = useState("");
  const navigate = useNavigate();
  const creation = useMutation({
    mutationFn: create,
    onSuccess: (created) => {
      if (created.kind === "created") {
        // The organization's general page is the first page it has.
        void navigate({
          to: "/o/$organizationId/settings",
          params: { organizationId: created.organizationId },
        });
      }
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    creation.mutate(name);
  }

  return (
    <form onSubmit={submit} noValidate>
      <p className="mt-4">{m.organization_create_intro()}</p>
      <TextField
        id="organization-name"
        autoComplete="organization"
        required
        maxLength={100}
        label={m.organization_name_label()}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      {creation.data?.kind === "invalid_name" && (
        <p role="alert" className="mt-2">
          {m.organization_name_invalid()}
        </p>
      )}
      {creation.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      <Button type="submit" className="mt-4" disabled={creation.isPending}>
        {m.organization_create_submit()}
      </Button>
    </form>
  );
}

export function CreateOrganizationPage() {
  return (
    <AccountPageFrame title={m.organization_create_title()}>
      {() => <CreateOrganizationForm />}
    </AccountPageFrame>
  );
}
