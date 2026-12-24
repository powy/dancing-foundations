import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { createFileRoute, Link, Navigate } from "@tanstack/react-router";
import { useFreshAccount } from "@/components/use-account";
import { m } from "@/lib/paraglide/messages";

export const Route = createFileRoute("/")({
  component: RootPage,
});

// A signed-in account goes to the main page of its default organization (ADR-0054); a visitor
// is told how to come in.
function RootPage() {
  const read = useFreshAccount();
  if (read.isFetchedAfterMount && read.isSuccess && read.data.kind === "account") {
    const organizationId = read.data.account.default_organization_id;
    return <Navigate to="/o/$organizationId" params={{ organizationId }} replace />;
  }
  return (
    <main className="mx-auto max-w-md p-6">
      {!read.isFetchedAfterMount && <p>{m.accounts_loading()}</p>}
      {read.isFetchedAfterMount && read.isError && <p role="alert">{m.accounts_failed()}</p>}
      {read.isFetchedAfterMount && read.isSuccess && (
        <p>
          <ParaglideMessage
            message={m.home_welcome}
            markup={{
              signup: ({ children }) => <Link to="/signup">{children}</Link>,
              signin: ({ children }) => <Link to="/sign-in">{children}</Link>,
            }}
          />
        </p>
      )}
    </main>
  );
}
