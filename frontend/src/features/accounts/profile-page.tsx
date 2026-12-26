import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import {
  accountDelete,
  accountExportGet,
  accountExportRequest,
  authEmailChange,
  authReauthenticate,
  authSignOutEverywhere,
} from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";
import { getLocale } from "@/lib/paraglide/runtime";
import { ProfileNameForm } from "./profile-name-form";

// What asking for an email change came to; a refusal is a value, a failure is thrown (ADR-0091).
type Asked = "sent" | "invalid_email" | "reauthentication_required" | "unavailable";

async function askForChange(email: string): Promise<Asked> {
  const language = emailLanguage();
  const { response, error } = await authEmailChange({
    body: { email, ...(language === undefined ? {} : { language }) },
  });
  if (response?.status === 202) {
    return "sent";
  }
  if (response?.status === 422) {
    return "invalid_email";
  }
  if (response?.status === 403 && error?.code === "reauthentication_required") {
    return "reauthentication_required";
  }
  return "unavailable";
}

async function reauthenticate(password: string): Promise<"recent" | "incorrect"> {
  const { response } = await authReauthenticate({ body: { password } });
  if (response?.status === 204) {
    return "recent";
  }
  if (response?.status === 403) {
    return "incorrect";
  }
  throw new Error("unexpected answer");
}

async function signOutEverywhere(): Promise<void> {
  const { response } = await authSignOutEverywhere();
  if (response?.status !== 204) {
    throw new Error("unexpected answer");
  }
}

// What asking to delete the account came to; a refusal is a value, a failure is thrown (ADR-0091).
type DeletionAsked = "started" | "incorrect" | "last_owner";

async function askToDelete(password: string): Promise<DeletionAsked> {
  // The proof is asked for again whatever the session's age: deleting cannot be undone.
  if ((await reauthenticate(password)) === "incorrect") {
    return "incorrect";
  }
  const language = emailLanguage();
  const { response } = await accountDelete({ body: language === undefined ? {} : { language } });
  if (response?.status === 202) {
    return "started";
  }
  if (response?.status === 409) {
    return "last_owner";
  }
  throw new Error("unexpected answer");
}

// Where the data export stands; a refusal is a value, a failure is thrown (ADR-0091).
type ExportStatus =
  | { kind: "none" }
  | { kind: "generating" }
  | { kind: "ready"; expiresAt: string };

const EXPORT_DOWNLOAD_PATH = "/api/account/export/download";
const EXPORT_POLL_MILLISECONDS = 2000;

async function readExport(): Promise<ExportStatus> {
  const { response, data } = await accountExportGet();
  if (response?.status === 404) {
    return { kind: "none" };
  }
  if (response?.status === 200 && data !== undefined) {
    return data.state === "ready" && data.expires_at !== null
      ? { kind: "ready", expiresAt: data.expires_at }
      : { kind: "generating" };
  }
  throw new Error("unexpected answer");
}

const exportOptions = queryOptions({
  queryKey: ["account-export"],
  queryFn: readExport,
  refetchInterval: (query) =>
    query.state.data?.kind === "generating" ? EXPORT_POLL_MILLISECONDS : false,
});

async function askForExport(): Promise<void> {
  const { response } = await accountExportRequest();
  // A `409` says one is already being made: the page shows it.
  if (response?.status !== 202 && response?.status !== 409) {
    throw new Error("unexpected answer");
  }
}

// The archive is downloaded by the browser itself, after a fresh proof of the password.
async function downloadExport(password: string): Promise<"started" | "incorrect"> {
  if ((await reauthenticate(password)) === "incorrect") {
    return "incorrect";
  }
  window.location.assign(EXPORT_DOWNLOAD_PATH);
  return "started";
}

function formatInstant(instant: string): string {
  return new Intl.DateTimeFormat(getLocale(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(instant),
  );
}

function DownloadExport({ expiresAt }: { expiresAt: string }) {
  const [password, setPassword] = useState("");
  const download = useMutation({ mutationFn: downloadExport });

  function submit(event: FormEvent) {
    event.preventDefault();
    download.mutate(password);
  }

  return (
    <form onSubmit={submit} noValidate>
      <p className="mt-2" role="status">
        {m.profile_export_ready({ date: formatInstant(expiresAt) })}
      </p>
      <TextField
        id="export-password"
        type="password"
        autoComplete="current-password"
        required
        label={m.profile_export_password_label()}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      {download.data === "incorrect" && (
        <p role="alert" className="mt-2">
          {m.profile_password_incorrect()}
        </p>
      )}
      {download.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      <Button type="submit" className="mt-4" disabled={download.isPending || password === ""}>
        {m.profile_export_download()}
      </Button>
    </form>
  );
}

function ExportData() {
  const queryClient = useQueryClient();
  // Whether this page asked for an archive: one that then disappears was given up.
  const [asked, setAsked] = useState(false);
  const status = useQuery(exportOptions);
  const request = useMutation({
    mutationFn: askForExport,
    onSuccess: async () => {
      setAsked(true);
      await queryClient.invalidateQueries({ queryKey: exportOptions.queryKey });
    },
  });

  if (status.isPending) {
    return <p className="mt-4">{m.accounts_loading()}</p>;
  }
  if (status.isError) {
    return (
      <p role="alert" className="mt-4">
        {m.accounts_failed()}
      </p>
    );
  }
  const current = status.data;
  return (
    <>
      <p className="mt-2">{m.profile_export_intro()}</p>
      {current.kind === "generating" && (
        <p role="status" className="mt-4">
          {m.profile_export_generating()}
        </p>
      )}
      {current.kind === "ready" && <DownloadExport expiresAt={current.expiresAt} />}
      {current.kind === "none" && asked && (
        <p role="alert" className="mt-4">
          {m.profile_export_failed()}
        </p>
      )}
      {request.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      {current.kind !== "generating" && (
        <Button
          type="button"
          className="mt-4"
          disabled={request.isPending}
          onClick={() => request.mutate()}
        >
          {current.kind === "ready" ? m.profile_export_again() : m.profile_export_submit()}
        </Button>
      )}
    </>
  );
}

function DeleteAccount() {
  const [password, setPassword] = useState("");
  const queryClient = useQueryClient();
  const deletion = useMutation({
    mutationFn: askToDelete,
    // Nothing read for another session stays in the cache (ADR-0024).
    onSuccess: (result) => {
      if (result === "started") {
        queryClient.clear();
      }
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    deletion.mutate(password);
  }

  if (deletion.data === "started") {
    return (
      <p role="status" className="mt-4">
        {m.profile_delete_started()}
      </p>
    );
  }
  return (
    <form onSubmit={submit} noValidate>
      <p className="mt-2">{m.profile_delete_warning()}</p>
      <TextField
        id="delete-password"
        type="password"
        autoComplete="current-password"
        required
        label={m.profile_delete_password_label()}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      {deletion.data === "incorrect" && (
        <p role="alert" className="mt-2">
          {m.profile_password_incorrect()}
        </p>
      )}
      {deletion.data === "last_owner" && (
        <p role="alert" className="mt-2">
          {m.profile_delete_last_owner()}
        </p>
      )}
      {deletion.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      <Button type="submit" className="mt-4" disabled={deletion.isPending || password === ""}>
        {m.profile_delete_submit()}
      </Button>
    </form>
  );
}

function EmailChangeForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const ask = useMutation({ mutationFn: askForChange });
  const proof = useMutation({
    mutationFn: async (input: { password: string; email: string }) => {
      const result = await reauthenticate(input.password);
      return result === "recent" ? askForChange(input.email) : result;
    },
  });
  // The second attempt, after the password, replaces the first answer.
  const result = proof.data ?? ask.data;
  const needsPassword = result === "reauthentication_required" || proof.data === "incorrect";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (needsPassword && password !== "") {
      proof.mutate({ password, email });
    } else {
      proof.reset();
      ask.mutate(email);
    }
  }

  if (result === "sent") {
    return (
      <p role="status" className="mt-4">
        {m.profile_email_sent()}
      </p>
    );
  }
  return (
    <form onSubmit={submit} noValidate>
      <TextField
        id="new-email"
        type="email"
        autoComplete="email"
        required
        label={m.profile_new_email_label()}
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      {needsPassword && (
        <>
          <p className="mt-4">{m.profile_password_needed()}</p>
          <TextField
            id="current-password"
            type="password"
            autoComplete="current-password"
            required
            label={m.accounts_password_label()}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </>
      )}
      {result === "incorrect" && (
        <p role="alert" className="mt-2">
          {m.profile_password_incorrect()}
        </p>
      )}
      {result === "invalid_email" && (
        <p role="alert" className="mt-2">
          {m.signup_invalid_email()}
        </p>
      )}
      {(result === "unavailable" || ask.isError || proof.isError) && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      <Button type="submit" className="mt-4" disabled={ask.isPending || proof.isPending}>
        {m.profile_email_submit()}
      </Button>
    </form>
  );
}

function SignOutEverywhere() {
  const queryClient = useQueryClient();
  const out = useMutation({
    mutationFn: signOutEverywhere,
    // Nothing read for another session stays in the cache (ADR-0024).
    onSuccess: () => queryClient.clear(),
  });
  if (out.isSuccess) {
    return (
      <p role="status" className="mt-4">
        {m.profile_signed_out_everywhere()}
      </p>
    );
  }
  return (
    <>
      {out.isError && (
        <p role="alert" className="mt-4">
          {m.accounts_failed()}
        </p>
      )}
      <Button className="mt-4" disabled={out.isPending} onClick={() => out.mutate()}>
        {m.profile_sign_out_everywhere()}
      </Button>
    </>
  );
}

export function ProfilePage() {
  return (
    <AccountPageFrame title={m.profile_title()}>
      {(account) => (
        <>
          <p className="mt-4">{m.profile_email({ email: account.email })}</p>
          <p className="mt-2">
            {account.display_name === null
              ? m.profile_name_empty()
              : m.profile_name({ name: account.display_name })}
          </p>
          <h2 className="mt-6 text-lg font-semibold">{m.profile_name_heading()}</h2>
          <ProfileNameForm key={account.id} accountId={account.id} />
          <h2 className="mt-6 text-lg font-semibold">{m.profile_email_heading()}</h2>
          <EmailChangeForm />
          <h2 className="mt-6 text-lg font-semibold">{m.profile_sessions_heading()}</h2>
          <SignOutEverywhere />
          <h2 className="mt-6 text-lg font-semibold">{m.profile_export_heading()}</h2>
          <ExportData />
          <h2 className="mt-6 text-lg font-semibold">{m.profile_delete_heading()}</h2>
          <DeleteAccount />
          <p className="mt-6">
            <Link to="/account/sign-in-methods">{m.profile_to_sign_in_methods()}</Link>
          </p>
        </>
      )}
    </AccountPageFrame>
  );
}
