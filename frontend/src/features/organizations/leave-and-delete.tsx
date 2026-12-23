import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { authReauthenticate, organizationDelete, organizationLeave } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { membersScope, organizationKey } from "./organization-keys";

// What leaving or deleting came to; a refusal is a value, a failure is thrown (ADR-0091).
type Left =
  | { kind: "done" }
  | { kind: "needs_confirmation" }
  | { kind: "wrong_name" }
  | { kind: "incorrect_password" }
  | { kind: "last_owner" }
  | { kind: "not_allowed" };

async function reauthenticate(password: string): Promise<boolean> {
  const { response } = await authReauthenticate({ body: { password } });
  if (response?.status === 204) {
    return true;
  }
  if (response?.status === 403) {
    return false;
  }
  throw new Error("unexpected answer");
}

type Confirmation = { password: string; name: string };

// A first try carries no confirmation: the API asks for the proof and the name only when the
// person is the last member, so only then is the form shown.
async function leave(
  organizationId: string,
  confirmation: Confirmation | undefined,
): Promise<Left> {
  if (confirmation !== undefined && !(await reauthenticate(confirmation.password))) {
    return { kind: "incorrect_password" };
  }
  const { response } = await organizationLeave({
    path: { organization_id: organizationId },
    ...(confirmation === undefined ? {} : { body: { name: confirmation.name } }),
  });
  switch (response?.status) {
    case 204:
      return { kind: "done" };
    case 403:
      return confirmation === undefined ? { kind: "needs_confirmation" } : { kind: "not_allowed" };
    case 422:
      return confirmation === undefined ? { kind: "needs_confirmation" } : { kind: "wrong_name" };
    case 409:
      return { kind: "last_owner" };
    default:
      throw new Error("unexpected answer");
  }
}

async function deleteOrganization(
  organizationId: string,
  confirmation: Confirmation,
): Promise<Left> {
  // The proof is asked for again whatever the session's age: deleting cannot be undone.
  if (!(await reauthenticate(confirmation.password))) {
    return { kind: "incorrect_password" };
  }
  const { response } = await organizationDelete({
    path: { organization_id: organizationId },
    body: { name: confirmation.name },
  });
  switch (response?.status) {
    case 204:
      return { kind: "done" };
    case 422:
      return { kind: "wrong_name" };
    case 403:
      return { kind: "not_allowed" };
    default:
      throw new Error("unexpected answer");
  }
}

function Problem({ result }: { result: Left | undefined }) {
  switch (result?.kind) {
    case "wrong_name":
      return (
        <p role="alert" className="mt-2">
          {m.organization_confirm_wrong_name()}
        </p>
      );
    case "incorrect_password":
      return (
        <p role="alert" className="mt-2">
          {m.organization_confirm_proof_refused()}
        </p>
      );
    case "last_owner":
      return (
        <p role="alert" className="mt-2">
          {m.organization_leave_last_owner()}
        </p>
      );
    case "not_allowed":
      return (
        <p role="alert" className="mt-2">
          {m.organization_not_allowed_action()}
        </p>
      );
    default:
      return null;
  }
}

function ConfirmationForm({
  idPrefix,
  submitLabel,
  pending,
  onSubmit,
}: {
  idPrefix: string;
  submitLabel: string;
  pending: boolean;
  onSubmit: (confirmation: Confirmation) => void;
}) {
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit({ password, name });
  }

  return (
    <form onSubmit={submit} noValidate>
      <TextField
        id={`${idPrefix}-name`}
        autoComplete="off"
        required
        label={m.organization_confirm_name_label()}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <TextField
        id={`${idPrefix}-password`}
        type="password"
        autoComplete="current-password"
        required
        label={m.accounts_password_label()}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Button type="submit" variant="outline" className="mt-4" disabled={pending}>
        {submitLabel}
      </Button>
    </form>
  );
}

// The person is back at the start page once they have no place in the organization any more.
function useGoHome(organizationId: string) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  return () => {
    // What was read of the organization is of no use to someone who has no place in it.
    queryClient.removeQueries({ queryKey: organizationKey(organizationId) });
    queryClient.removeQueries({ queryKey: membersScope(organizationId) });
    void navigate({ to: "/" });
  };
}

export function LeaveOrganization({ organizationId }: { organizationId: string }) {
  const goHome = useGoHome(organizationId);
  const attempt = useMutation({
    mutationFn: (confirmation: Confirmation | undefined) => leave(organizationId, confirmation),
    onSuccess: (result) => {
      if (result.kind === "done") {
        goHome();
      }
    },
  });
  const result = attempt.data;
  return (
    <section>
      <h2 className="mt-8 text-lg font-semibold">{m.organization_leave_heading()}</h2>
      {result?.kind === "needs_confirmation" ||
      result?.kind === "wrong_name" ||
      result?.kind === "incorrect_password" ? (
        <>
          <p className="mt-2">{m.organization_leave_last_member()}</p>
          <ConfirmationForm
            idPrefix="leave"
            submitLabel={m.organization_leave_confirm_submit()}
            pending={attempt.isPending}
            onSubmit={(confirmation) => attempt.mutate(confirmation)}
          />
        </>
      ) : (
        <Button
          type="button"
          variant="outline"
          className="mt-2"
          disabled={attempt.isPending}
          onClick={() => attempt.mutate(undefined)}
        >
          {m.organization_leave_submit()}
        </Button>
      )}
      <Problem result={result} />
      {attempt.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </section>
  );
}

export function DeleteOrganization({ organizationId }: { organizationId: string }) {
  const goHome = useGoHome(organizationId);
  const deletion = useMutation({
    mutationFn: (confirmation: Confirmation) => deleteOrganization(organizationId, confirmation),
    onSuccess: (result) => {
      if (result.kind === "done") {
        goHome();
      }
    },
  });
  return (
    <section>
      <h2 className="mt-8 text-lg font-semibold">{m.organization_delete_heading()}</h2>
      <p className="mt-2">{m.organization_delete_warning()}</p>
      <ConfirmationForm
        idPrefix="delete"
        submitLabel={m.organization_delete_submit()}
        pending={deletion.isPending}
        onSubmit={(confirmation) => deletion.mutate(confirmation)}
      />
      <Problem result={deletion.data} />
      {deletion.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </section>
  );
}
