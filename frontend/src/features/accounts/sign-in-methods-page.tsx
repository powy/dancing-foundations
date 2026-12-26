import { useMutation } from "@tanstack/react-query";
import { AccountPageFrame } from "@/components/account-page-frame";
import { Button } from "@/components/ui/button";
import { useSignInMethods } from "@/components/use-sign-in-methods";
import { authPasswordReset } from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";

// Changing the password goes through the link of an email to the account's address, the same
// flow as a forgotten password (ADR-0070).
async function sendLink(email: string): Promise<void> {
  const language = emailLanguage();
  const { response } = await authPasswordReset({
    body: { email, ...(language === undefined ? {} : { language }) },
  });
  if (response?.status !== 202) {
    throw new Error("unexpected answer");
  }
}

function Methods({ email }: { email: string }) {
  const methods = useSignInMethods();
  const link = useMutation({ mutationFn: sendLink });
  const hasPassword = methods.data?.some((method) => method.kind === "password") === true;
  return (
    <>
      {methods.isError && (
        <p role="alert" className="mt-4">
          {m.accounts_failed()}
        </p>
      )}
      {methods.data !== undefined && (
        <ul className="mt-4 list-disc pl-6">
          {methods.data.map((method) => (
            <li key={method.id}>
              {method.kind === "password"
                ? m.methods_local()
                : m.methods_provider({ issuer: method.issuer ?? "" })}
            </li>
          ))}
        </ul>
      )}
      {methods.data?.length === 0 && <p className="mt-4">{m.methods_none()}</p>}
      {methods.data !== undefined && (
        <>
          <h2 className="mt-6 text-lg font-semibold">{m.methods_password_heading()}</h2>
          <p className="mt-2">
            {hasPassword ? m.methods_change_intro({ email }) : m.methods_add_intro({ email })}
          </p>
          {link.isSuccess ? (
            <p role="status" className="mt-4">
              {m.methods_link_sent()}
            </p>
          ) : (
            <>
              {link.isError && (
                <p role="alert" className="mt-4">
                  {m.accounts_failed()}
                </p>
              )}
              <Button className="mt-4" disabled={link.isPending} onClick={() => link.mutate(email)}>
                {m.methods_send_link()}
              </Button>
            </>
          )}
        </>
      )}
    </>
  );
}

export function SignInMethodsPage() {
  return (
    <AccountPageFrame title={m.methods_title()}>
      {(account) => <Methods email={account.email} />}
    </AccountPageFrame>
  );
}
