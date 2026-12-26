import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useEffect, useState } from "react";
import { HomeLink } from "@/components/home-link";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { authSignUpComplete } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

// The version of the terms shown here is the one the backend asks for by default
// (`APP_TERMS_VERSION`); a backend that asks for another refuses it with a field error.
export const TERMS_VERSION = "1";

export type FieldProblem = { code: string; params: Record<string, number> };

// What completing came to: the account, or the reason it was refused (ADR-0091).
export type Completed =
  | { kind: "created"; email: string }
  | { kind: "invalid_link" }
  | { kind: "address_taken" }
  | { kind: "fields"; problems: ReadonlyArray<FieldProblem> };

async function complete(input: { token: string; password: string }): Promise<Completed> {
  const { data, error, response } = await authSignUpComplete({
    body: { ...input, terms_version: TERMS_VERSION },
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

// The token is in the fragment, which a browser never sends to a server (ADR-0050).
export function tokenOfFragment(fragment: string): string | undefined {
  const token = new URLSearchParams(fragment.replace(/^#/, "")).get("token");
  return token === null || token === "" ? undefined : token;
}

export function problemText(problem: FieldProblem): string {
  switch (problem.code) {
    case "string_too_short":
      return m.complete_password_too_short({ min: problem.params.min_length ?? 0 });
    case "string_too_long":
      return m.complete_password_too_long({ max: problem.params.max_length ?? 0 });
    case "password_too_common":
      return m.complete_password_too_common();
    case "invalid_choice":
      return m.complete_terms_changed();
    default:
      return m.accounts_failed();
  }
}

export function CompleteSignUpPage() {
  const [token] = useState(() => tokenOfFragment(window.location.hash));
  const [password, setPassword] = useState("");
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
      submit.mutate({ token, password });
    }
  }

  const result = submit.data;
  if (result?.kind === "created") {
    return (
      <main className="mx-auto max-w-md p-6">
        <h1 className="text-xl font-semibold">{m.complete_title()}</h1>
        <p role="status" className="mt-4">
          {m.complete_done({ email: result.email })}
        </p>
        <HomeLink />
      </main>
    );
  }

  const askAgain = {
    link: ({ children }: { children?: React.ReactNode }) => <Link to="/signup">{children}</Link>,
  };
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.complete_title()}</h1>
      {token === undefined || result?.kind === "invalid_link" ? (
        <p role="alert" className="mt-4">
          <ParaglideMessage
            message={token === undefined ? m.complete_missing_link : m.complete_invalid_link}
            markup={askAgain}
          />
        </p>
      ) : (
        <form onSubmit={onSubmit} noValidate>
          <TextField
            id="password"
            type="password"
            autoComplete="new-password"
            required
            label={m.accounts_password_label()}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <div className="mt-4 flex items-center gap-2">
            <input
              id="terms"
              type="checkbox"
              checked={accepted}
              onChange={(event) => setAccepted(event.target.checked)}
            />
            <label htmlFor="terms">{m.complete_terms()}</label>
          </div>
          {result?.kind === "fields" &&
            result.problems.map((problem) => (
              <p role="alert" className="mt-2" key={problem.code}>
                {problemText(problem)}
              </p>
            ))}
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
