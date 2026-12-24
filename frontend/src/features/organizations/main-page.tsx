import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { AccountMenu } from "@/components/account-menu";
import { AccountPageFrame } from "@/components/account-page-frame";
import { HomeLink } from "@/components/home-link";
import { m } from "@/lib/paraglide/messages";
import { organizationOptions } from "./organization-query";

function Main({ organizationId }: { organizationId: string }) {
  const reading = useQuery(organizationOptions(organizationId));
  if (reading.isPending) {
    return <p className="mt-4">{m.accounts_loading()}</p>;
  }
  if (reading.isError) {
    return (
      <p role="alert" className="mt-4">
        {m.accounts_failed()}
      </p>
    );
  }
  if (reading.data.kind === "not_found") {
    return (
      <p role="alert" className="mt-4">
        {m.organization_not_found()}
      </p>
    );
  }
  const { organization } = reading.data;
  return (
    <>
      {/* The personal organization's name is written here, in the interface's language, never
          stored (ADR-0054). */}
      <h2 className="mt-4 text-lg font-semibold">
        {organization.name ?? m.organization_personal_name()}
      </h2>
      <p className="mt-2">
        <Link to="/o/$organizationId/items" params={{ organizationId }}>
          {m.organization_items_link()}
        </Link>
      </p>
      {/* Not offered for the personal organization (C01). */}
      {!organization.is_personal && (
        <p className="mt-2">
          <Link to="/o/$organizationId/settings" params={{ organizationId }}>
            {m.organization_settings_title()}
          </Link>
        </p>
      )}
    </>
  );
}

export function OrganizationMainPage() {
  const { organizationId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.main_title()} homeLink={false}>
      {(account) =>
        organizationId === undefined ? null : (
          <>
            <AccountMenu />
            <Main organizationId={organizationId} />
            {/* The home page is the default organization's main page: no link from it to itself. */}
            {organizationId !== account.default_organization_id && <HomeLink />}
          </>
        )
      }
    </AccountPageFrame>
  );
}
