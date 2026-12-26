import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useEffect, useState } from "react";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { authPasswordResetComplete } from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";
import { type FieldProblem, problemText, tokenOfFragment } from "./complete-sign-up-page";

// What choosing a password came to: the reason it was refused, or that it is changed (ADR-0091).
type Changed =
  | { kind: "changed" }
  | { kind: "invalid_link" }
  | { kind: "fields"; problems: ReadonlyArray<FieldProblem> };

async function change(input: { token: string; password: string }): Promise<Changed> {
  const language = emailLanguage();
  const { response, error } = await authPasswordResetComplete({
    body: { ...input, ...(language === undefined ? {} : { language }) },
  });
  if (response?.status === 204) {
    return { kind: "changed" };
  }
  if (response?.status === 400) {
    return { kind: "invalid_link" };
  }
  if (response?.status === 422 && error !== undefined && "errors" in error) {
    return { kind: "fields", problems: error.errors };
  }
  throw new Error("unexpected answer");
}

// The page opens from the link of an email and changes nothing until the person submits the form:
// a mail scanner that opens the link consumes nothing.
export function ResetPasswordPage() {
  const [token] = useState(() => tokenOfFragment(window.location.hash));
  const [password, setPassword] = useState("");
  const queryClient = useQueryClient();
  const submit = useMutation({
    mutationFn: change,
    // Nothing read for another session stays in the cache (ADR-0024).
    onSuccess: (result) => {
      if (result.kind === "changed") {
        queryClient.clear();
      }
    },
  });

  // The link stays out of the address bar and the history once read (ADR-0050).
  useEffect(() => {
    if (window.location.hash !== "") {
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }, []);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (token !== undefined) {
      submit.mutate({ token, password });
    }
  }

  const result = submit.data;
  if (result?.kind === "changed") {
    return (
      <main className="mx-auto max-w-md p-6">
        <h1 className="text-xl font-semibold">{m.reset_title()}</h1>
        <p role="status" className="mt-4">
          <ParaglideMessage
            message={m.reset_done}
            markup={{ link: ({ children }) => <Link to="/sign-in">{children}</Link> }}
          />
        </p>
      </main>
    );
  }

  const askAgain = {
    link: ({ children }: { children?: React.ReactNode }) => (
      <Link to="/forgot-password">{children}</Link>
    ),
  };
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.reset_title()}</h1>
      {token === undefined || result?.kind === "invalid_link" ? (
        <p role="alert" className="mt-4">
          <ParaglideMessage
            message={token === undefined ? m.reset_missing_link : m.reset_invalid_link}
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
            label={m.reset_password_label()}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          {result?.kind === "fields" &&
            result.problems.map((problem) => (
              <p role="alert" className="mt-2" key={problem.code}>
                {problemText(problem)}
              </p>
            ))}
          {submit.isError && (
            <p role="alert" className="mt-2">
              {m.accounts_failed()}
            </p>
          )}
          <Button type="submit" className="mt-4" disabled={submit.isPending}>
            {m.reset_submit()}
          </Button>
        </form>
      )}
    </main>
  );
}
