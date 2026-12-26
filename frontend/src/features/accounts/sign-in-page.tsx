import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { HomeLink } from "@/components/home-link";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { authSignIn } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

type SignedIn = { kind: "signed_in"; email: string } | { kind: "refused" };

async function signIn(input: { email: string; password: string }): Promise<SignedIn> {
  const { data, response } = await authSignIn({ body: input });
  if (data !== undefined) {
    return { kind: "signed_in", email: data.email };
  }
  // The same refusal whatever the reason: the API tells nothing about accounts.
  if (response?.status === 401 || response?.status === 422) {
    return { kind: "refused" };
  }
  throw new Error("unexpected answer");
}

// What the return from an identity provider says in the address: an email is on its way
// (`oidc=check-email`) or the sign-in did not work (`error=oidc`), never why (ADR-0070).
function returnOfProvider(search: string): { oidc: boolean; error: boolean } {
  const asked = new URLSearchParams(search);
  return { oidc: asked.get("oidc") === "check-email", error: asked.get("error") === "oidc" };
}

export function SignInPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const queryClient = useQueryClient();
  const attempt = useMutation({
    mutationFn: signIn,
    // Nothing read for another session stays in the cache (ADR-0024).
    onSuccess: (result) => {
      if (result.kind === "signed_in") {
        queryClient.clear();
      }
    },
  });
  const [returned] = useState(() => returnOfProvider(window.location.search));

  function submit(event: FormEvent) {
    event.preventDefault();
    attempt.mutate({ email, password });
  }

  const result = attempt.data;
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.signin_title()}</h1>
      {returned.oidc && (
        <p role="status" className="mt-4">
          {m.signin_check_email()}
        </p>
      )}
      {returned.error && (
        <p role="alert" className="mt-4">
          {m.signin_provider_refused()}
        </p>
      )}
      {result?.kind === "signed_in" ? (
        <>
          <p role="status" className="mt-4">
            <ParaglideMessage
              message={m.signin_done}
              inputs={{ email: result.email }}
              markup={{ link: ({ children }) => <Link to="/sign-out">{children}</Link> }}
            />
          </p>
          <HomeLink />
        </>
      ) : (
        <form onSubmit={submit} noValidate>
          <TextField
            id="email"
            type="email"
            autoComplete="username"
            required
            label={m.accounts_email_label()}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
          <TextField
            id="password"
            type="password"
            autoComplete="current-password"
            required
            label={m.accounts_password_label()}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          {result?.kind === "refused" && (
            <p role="alert" className="mt-2">
              {m.signin_refused()}
            </p>
          )}
          {attempt.isError && (
            <p role="alert" className="mt-2">
              {m.accounts_failed()}
            </p>
          )}
          <Button type="submit" className="mt-4" disabled={attempt.isPending}>
            {m.signin_submit()}
          </Button>
        </form>
      )}
      <p className="mt-4">
        <ParaglideMessage
          message={m.signin_forgot}
          markup={{ link: ({ children }) => <Link to="/forgot-password">{children}</Link> }}
        />
      </p>
      <p className="mt-2">
        <ParaglideMessage
          message={m.signin_to_sign_up}
          markup={{ link: ({ children }) => <Link to="/signup">{children}</Link> }}
        />
      </p>
    </main>
  );
}
