import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { authEmailChange, authReauthenticate, authSignOutEverywhere } from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";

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
  const out = useMutation({ mutationFn: signOutEverywhere });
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
          <h2 className="mt-6 text-lg font-semibold">{m.profile_email_heading()}</h2>
          <EmailChangeForm />
          <h2 className="mt-6 text-lg font-semibold">{m.profile_sessions_heading()}</h2>
          <SignOutEverywhere />
          <p className="mt-6">
            <Link to="/account/sign-in-methods">{m.profile_to_sign_in_methods()}</Link>
          </p>
        </>
      )}
    </AccountPageFrame>
  );
}
