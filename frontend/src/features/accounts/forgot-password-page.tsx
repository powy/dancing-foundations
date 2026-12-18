import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { authPasswordReset } from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";

// What asking for a link came to; a refusal is a value, a failure is thrown (ADR-0091). The
// answer is the same whether or not the address has an account.
type Asked = "sent" | "invalid_email" | "unavailable";

async function askForLink(email: string): Promise<Asked> {
  const language = emailLanguage();
  const { response } = await authPasswordReset({
    body: { email, ...(language === undefined ? {} : { language }) },
  });
  if (response?.status === 202) {
    return "sent";
  }
  return response?.status === 422 ? "invalid_email" : "unavailable";
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const ask = useMutation({ mutationFn: askForLink });

  function submit(event: FormEvent) {
    event.preventDefault();
    ask.mutate(email);
  }

  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.forgot_title()}</h1>
      {ask.data === "sent" ? (
        <p role="status" className="mt-4">
          {m.forgot_sent()}
        </p>
      ) : (
        <form onSubmit={submit} noValidate>
          <p className="mt-4">{m.forgot_intro()}</p>
          <TextField
            id="email"
            type="email"
            autoComplete="email"
            required
            label={m.accounts_email_label()}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
          {ask.data === "invalid_email" && (
            <p role="alert" className="mt-2">
              {m.signup_invalid_email()}
            </p>
          )}
          {(ask.data === "unavailable" || ask.isError) && (
            <p role="alert" className="mt-2">
              {m.forgot_unavailable()}
            </p>
          )}
          <Button type="submit" className="mt-4" disabled={ask.isPending}>
            {ask.isPending ? m.signup_sending() : m.signup_submit()}
          </Button>
        </form>
      )}
      <p className="mt-4">
        <ParaglideMessage
          message={m.forgot_to_sign_in}
          markup={{ link: ({ children }) => <Link to="/sign-in">{children}</Link> }}
        />
      </p>
    </main>
  );
}
