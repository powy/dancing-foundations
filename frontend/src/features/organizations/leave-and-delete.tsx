import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { IdentityProofField } from "@/components/identity-proof-field";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { type IdentityProof, useIdentityProof } from "@/components/use-identity-proof";
import { organizationDelete, organizationLeave } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { membersScope, organizationKey } from "./organization-keys";

// What leaving or deleting came to; a refusal is a value, a failure is thrown (ADR-0091).
type Left =
  | "done"
  | "needs_confirmation"
  | "wrong_name"
  | "last_owner"
  | "not_allowed"
  | "reauthentication_required";

// A first try carries no name: the API asks for the proof and the name only when the person is the
// last member, so only then is the form shown.
async function leave(organizationId: string, name: string | undefined): Promise<Left> {
  const { response, error } = await organizationLeave({
    path: { organization_id: organizationId },
    ...(name === undefined ? {} : { body: { name } }),
  });
  switch (response?.status) {
    case 204:
      return "done";
    case 403:
      if (name === undefined) {
        return "needs_confirmation";
      }
      return error?.code === "reauthentication_required" ? error.code : "not_allowed";
    case 422:
      return name === undefined ? "needs_confirmation" : "wrong_name";
    case 409:
      return "last_owner";
    default:
      throw new Error("unexpected answer");
  }
}

async function deleteOrganization(organizationId: string, name: string): Promise<Left> {
  const { response, error } = await organizationDelete({
    path: { organization_id: organizationId },
    body: { name },
  });
  switch (response?.status) {
    case 204:
      return "done";
    case 422:
      return "wrong_name";
    case 403:
      return error?.code === "reauthentication_required" ? error.code : "not_allowed";
    default:
      throw new Error("unexpected answer");
  }
}

function Problem({ result }: { result: Left | "unproven" | undefined }) {
  switch (result) {
    case "wrong_name":
      return (
        <p role="alert" className="mt-2">
          {m.organization_confirm_wrong_name()}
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
  proof,
  pending,
  onSubmit,
}: {
  idPrefix: string;
  submitLabel: string;
  proof: IdentityProof;
  pending: boolean;
  onSubmit: (name: string) => void;
}) {
  const [name, setName] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit(name);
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
      <IdentityProofField
        proof={proof}
        idPrefix={idPrefix}
        passwordLabel={m.accounts_password_label()}
      />
      <Button
        type="submit"
        variant="outline"
        className="mt-4"
        disabled={pending || !proof.isEntered}
      >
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
  const proof = useIdentityProof();
  // The form stays while an attempt runs: what was typed, and the code sent, are kept.
  const [isConfirming, setIsConfirming] = useState(false);
  const attempt = useMutation({
    mutationFn: (name: string | undefined) =>
      name === undefined
        ? leave(organizationId, undefined)
        : proof.proveThen(() => leave(organizationId, name)),
    onSuccess: (result) => {
      if (result === "done") {
        goHome();
        return;
      }
      setIsConfirming(
        result === "needs_confirmation" || result === "wrong_name" || result === "unproven",
      );
    },
  });
  return (
    <section>
      <h2 className="mt-8 text-lg font-semibold">{m.organization_leave_heading()}</h2>
      {isConfirming ? (
        <>
          <p className="mt-2">{m.organization_leave_last_member()}</p>
          <ConfirmationForm
            idPrefix="leave"
            submitLabel={m.organization_leave_confirm_submit()}
            proof={proof}
            pending={attempt.isPending}
            onSubmit={(name) => attempt.mutate(name)}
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
      <Problem result={attempt.data} />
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
  const proof = useIdentityProof();
  // The proof is asked for again whatever the session's age: deleting cannot be undone.
  const deletion = useMutation({
    mutationFn: (name: string) => proof.proveThen(() => deleteOrganization(organizationId, name)),
    onSuccess: (result) => {
      if (result === "done") {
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
        proof={proof}
        pending={deletion.isPending}
        onSubmit={(name) => deletion.mutate(name)}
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
