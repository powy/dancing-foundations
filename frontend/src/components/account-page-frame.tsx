import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { HomeLink } from "@/components/home-link";
import { useAccount } from "@/components/use-account";
import type { AccountResponse } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";

type Props = {
  title: string;
  children: (account: AccountResponse) => ReactNode;
  // Whether a signed-in account sees the way home here; a page that is home places its own.
  homeLink?: boolean;
};

// The part every page that needs a session shares: its title, what to show while the account is
// read, the invitation to sign in, and the way home.
export function AccountPageFrame({ title, children, homeLink = true }: Props) {
  const read = useAccount();
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{title}</h1>
      {read.isPending && <p className="mt-4">{m.accounts_loading()}</p>}
      {read.isError && (
        <p role="alert" className="mt-4">
          {m.accounts_failed()}
        </p>
      )}
      {read.data?.kind === "signed_out" && (
        <p role="status" className="mt-4">
          <ParaglideMessage
            message={m.account_signed_out}
            markup={{ link: ({ children: text }) => <Link to="/sign-in">{text}</Link> }}
          />
        </p>
      )}
      {read.data?.kind === "account" && children(read.data.account)}
      {(homeLink || read.data?.kind !== "account") && <HomeLink />}
    </main>
  );
}
