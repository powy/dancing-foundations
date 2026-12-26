import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { accountProfileGet, accountProfileUpdate, type ProfileResponse } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

const MAX_NAME_LENGTH = 100;

async function readProfile(): Promise<ProfileResponse> {
  const { data } = await accountProfileGet();
  if (data === undefined) {
    throw new Error("unexpected answer");
  }
  return data;
}

// Kept per account, read each time the page opens and forgotten once it is left: the form keeps the
// profile it started from, so it must not start from an old reading.
const profileOptions = (accountId: string) =>
  queryOptions({
    queryKey: ["account-profile", accountId],
    queryFn: readProfile,
    refetchOnMount: "always",
    gcTime: 0,
  });

// What saving came to; a refusal is a value, a failure is thrown (ADR-0091).
type Saved =
  | { kind: "saved"; profile: ProfileResponse }
  | { kind: "invalid" }
  | { kind: "changed_elsewhere" };

async function saveName(displayed: ProfileResponse, typed: string): Promise<Saved> {
  const trimmed = typed.trim();
  const name = trimmed === "" ? null : trimmed;
  // The API gives a new version to the same name too, which would refuse a form open elsewhere.
  if (name === displayed.display_name) {
    return { kind: "saved", profile: displayed };
  }
  const { data, response } = await accountProfileUpdate({
    body: { display_name: name },
    headers: { "If-Match": `"${displayed.version}"` },
  });
  if (data !== undefined) {
    return { kind: "saved", profile: data };
  }
  switch (response?.status) {
    case 422:
      return { kind: "invalid" };
    case 412:
      return { kind: "changed_elsewhere" };
    default:
      throw new Error("unexpected answer");
  }
}

function NameForm({
  initial,
  onReload,
}: {
  initial: ProfileResponse;
  onReload: () => Promise<void>;
}) {
  const queryClient = useQueryClient();
  // The profile the name was typed over. Its version goes back in `If-Match`, not the one the cache
  // holds now, or a change made elsewhere would be overwritten unseen (ADR-0067).
  const [displayed, setDisplayed] = useState(initial);
  const [name, setName] = useState(initial.display_name ?? "");
  const change = useMutation({
    mutationFn: () => saveName(displayed, name),
    onSuccess: (result) => {
      if (result.kind === "saved") {
        setDisplayed(result.profile);
        setName(result.profile.display_name ?? "");
        if (result.profile.version !== displayed.version) {
          // The name is also in the account and in the lists of members. Everything is marked as
          // old, since the keys of those lists belong to a feature this one cannot import.
          void queryClient.invalidateQueries();
        }
      }
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate();
  }

  return (
    <form onSubmit={submit} noValidate>
      {/* Held while a save is under way, so its answer never replaces a name typed since. */}
      <fieldset disabled={change.isPending}>
        <TextField
          id="display-name"
          autoComplete="name"
          maxLength={MAX_NAME_LENGTH}
          aria-describedby="display-name-note"
          label={m.profile_name_label()}
          value={name}
          onChange={(event) => {
            // What the last save came to says nothing about the name typed now.
            change.reset();
            setName(event.target.value);
          }}
        />
        <p id="display-name-note" className="mt-2 text-sm">
          {m.profile_name_note()}
        </p>
        <Button type="submit" className="mt-4">
          {m.profile_name_submit()}
        </Button>
      </fieldset>
      {change.data?.kind === "saved" && (
        <p role="status" className="mt-2">
          {m.profile_name_saved()}
        </p>
      )}
      {change.data?.kind === "invalid" && (
        <p role="alert" className="mt-2">
          {m.profile_name_invalid()}
        </p>
      )}
      {change.data?.kind === "changed_elsewhere" && (
        <p role="alert" className="mt-2">
          {m.profile_name_changed_elsewhere()}{" "}
          <Button type="button" variant="outline" size="sm" onClick={() => void onReload()}>
            {m.profile_name_reload()}
          </Button>
        </p>
      )}
      {change.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </form>
  );
}

export function ProfileNameForm({ accountId }: { accountId: string }) {
  const reading = useQuery(profileOptions(accountId));
  const [reloads, setReloads] = useState(0);
  if (reading.isPending || !reading.isFetchedAfterMount) {
    return <p className="mt-4">{m.accounts_loading()}</p>;
  }
  // Only when nothing was read: a later reading that fails leaves the form and the name typed.
  if (reading.isLoadingError) {
    return (
      <p role="alert" className="mt-4">
        {m.accounts_failed()}
      </p>
    );
  }
  return (
    // Keyed by the number of reloads, so the form starts again from what was just read.
    <NameForm
      key={reloads}
      initial={reading.data}
      onReload={async () => {
        const { isSuccess } = await reading.refetch();
        if (isSuccess) {
          setReloads((count) => count + 1);
        }
      }}
    />
  );
}
