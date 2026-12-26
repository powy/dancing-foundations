import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useEffect, useState } from "react";
import { HomeLink } from "@/components/home-link";
import { Button } from "@/components/ui/button";
import { authOidcSignUpComplete } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { type Completed, TERMS_VERSION, tokenOfFragment } from "./complete-sign-up-page";

// The page of the link a person gets after arriving through a sign-in provider: it asks for the
// terms, then creates the account with that provider's sign-in method and no password.
async function complete(token: string): Promise<Completed> {
  const { data, error, response } = await authOidcSignUpComplete({
    body: { token, terms_version: TERMS_VERSION },
  });
  if (data !== undefined) {
    return { kind: "created", email: data.email };
  }
  if (response?.status === 400) {
    return { kind: "invalid_link" };
  }
  if (response?.status === 409) {
    return { kind: "address_taken" };
  }
  if (response?.status === 422 && error !== undefined && "errors" in error) {
    return { kind: "fields", problems: error.errors };
  }
  throw new Error("unexpected answer");
}

export function ProviderSignUpPage() {
  const [token] = useState(() => tokenOfFragment(window.location.hash));
  const [accepted, setAccepted] = useState(false);
  const queryClient = useQueryClient();
  const submit = useMutation({
    mutationFn: complete,
    // Nothing read for another session stays in the cache (ADR-0024).
    onSuccess: (result) => {
      if (result.kind === "created") {
        queryClient.clear();
      }
    },
  });

  // The link stays out of the address bar and the history once read.
  useEffect(() => {
    if (window.location.hash !== "") {
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }, []);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (token !== undefined && accepted) {
      submit.mutate(token);
    }
  }

  const result = submit.data;
  if (result?.kind === "created") {
    return (
      <main className="mx-auto max-w-md p-6">
        <h1 className="text-xl font-semibold">{m.provider_title()}</h1>
        <p role="status" className="mt-4">
          {m.complete_done({ email: result.email })}
        </p>
        <HomeLink />
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.provider_title()}</h1>
      {token === undefined || result?.kind === "invalid_link" ? (
        <p role="alert" className="mt-4">
          <ParaglideMessage
            message={token === undefined ? m.complete_missing_link : m.complete_invalid_link}
            markup={{ link: ({ children }) => <Link to="/sign-in">{children}</Link> }}
          />
        </p>
      ) : (
        <form onSubmit={onSubmit} noValidate>
          <p className="mt-4">{m.provider_intro()}</p>
          <div className="mt-4 flex items-center gap-2">
            <input
              id="terms"
              type="checkbox"
              checked={accepted}
              onChange={(event) => setAccepted(event.target.checked)}
            />
            <label htmlFor="terms">{m.complete_terms()}</label>
          </div>
          {result?.kind === "fields" && (
            <p role="alert" className="mt-2">
              {m.complete_terms_changed()}
            </p>
          )}
          {result?.kind === "address_taken" && (
            <p role="alert" className="mt-2">
              <ParaglideMessage
                message={m.complete_taken}
                markup={{ link: ({ children }) => <Link to="/sign-in">{children}</Link> }}
              />
            </p>
          )}
          {submit.isError && (
            <p role="alert" className="mt-2">
              {m.accounts_failed()}
            </p>
          )}
          <Button type="submit" className="mt-4" disabled={submit.isPending || !accepted}>
            {m.complete_submit()}
          </Button>
        </form>
      )}
    </main>
  );
}
