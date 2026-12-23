import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { type OrganizationResponse, organizationGet, organizationUpdate } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { DeleteOrganization, LeaveOrganization } from "./leave-and-delete";
import { organizationKey } from "./organization-keys";

// What reading the organization came to: not being a member is a value, a failure is thrown
// (ADR-0091).
type Read = { kind: "organization"; organization: OrganizationResponse } | { kind: "not_found" };

async function read(organizationId: string): Promise<Read> {
  const { data, response } = await organizationGet({ path: { organization_id: organizationId } });
  if (data !== undefined) {
    return { kind: "organization", organization: data };
  }
  if (response?.status === 404) {
    return { kind: "not_found" };
  }
  throw new Error("unexpected answer");
}

const organizationOptions = (organizationId: string) =>
  queryOptions({ queryKey: organizationKey(organizationId), queryFn: () => read(organizationId) });

type Renamed =
  | { kind: "renamed"; organization: OrganizationResponse }
  | { kind: "invalid_name" }
  | { kind: "not_allowed" }
  | { kind: "changed_elsewhere" };

// The version the form displayed goes back in `If-Match`, not the one a cache holds now (ADR-0067).
async function rename(organization: OrganizationResponse, name: string): Promise<Renamed> {
  const { data, response } = await organizationUpdate({
    path: { organization_id: organization.id },
    body: { name },
    headers: { "If-Match": `"${organization.version}"` },
  });
  if (data !== undefined) {
    return { kind: "renamed", organization: data };
  }
  switch (response?.status) {
    case 422:
      return { kind: "invalid_name" };
    case 403:
      return { kind: "not_allowed" };
    case 412:
      return { kind: "changed_elsewhere" };
    default:
      throw new Error("unexpected answer");
  }
}

function roleName(role: OrganizationResponse["role"]): string {
  switch (role) {
    case "owner":
      return m.organization_role_owner();
    case "admin":
      return m.organization_role_admin();
    case "member":
      return m.organization_role_member();
  }
}

function RenameForm({
  organization,
  onReload,
}: {
  organization: OrganizationResponse;
  onReload: () => Promise<void>;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(organization.name ?? "");
  const change = useMutation({
    mutationFn: (newName: string) => rename(organization, newName),
    onSuccess: (result) => {
      if (result.kind === "renamed") {
        queryClient.setQueryData(organizationOptions(organization.id).queryKey, {
          kind: "organization",
          organization: result.organization,
        });
      }
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate(name);
  }

  const result = change.data;
  return (
    <form onSubmit={submit} noValidate>
      <TextField
        id="organization-name"
        required
        maxLength={100}
        label={m.organization_name_label()}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      {result?.kind === "renamed" && (
        <p role="status" className="mt-2">
          {m.organization_saved()}
        </p>
      )}
      {result?.kind === "invalid_name" && (
        <p role="alert" className="mt-2">
          {m.organization_name_invalid()}
        </p>
      )}
      {result?.kind === "not_allowed" && (
        <p role="alert" className="mt-2">
          {m.organization_not_allowed()}
        </p>
      )}
      {result?.kind === "changed_elsewhere" && (
        <p role="alert" className="mt-2">
          {m.organization_changed_elsewhere()}{" "}
          <Button type="button" variant="outline" size="sm" onClick={() => void onReload()}>
            {m.organization_reload()}
          </Button>
        </p>
      )}
      {change.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      <Button type="submit" className="mt-4" disabled={change.isPending}>
        {m.organization_rename_submit()}
      </Button>
    </form>
  );
}

function General({ organizationId }: { organizationId: string }) {
  const queryClient = useQueryClient();
  const reading = useQuery(organizationOptions(organizationId));
  const [reloads, setReloads] = useState(0);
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
      <h2 className="mt-6 text-lg font-semibold">{m.organization_general_heading()}</h2>
      <p className="mt-2">{m.organization_role({ role: roleName(organization.role) })}</p>
      <p className="mt-2">
        <Link to="/o/$organizationId/items" params={{ organizationId }}>
          {m.organization_items_link()}
        </Link>
      </p>
      {organization.role === "owner" && (
        <p className="mt-2">
          <Link to="/o/$organizationId/settings/activity" params={{ organizationId }}>
            {m.organization_activity_link()}
          </Link>
        </p>
      )}
      {organization.is_personal ? (
        <p className="mt-4">{m.organization_personal_notice()}</p>
      ) : (
        <>
          <p className="mt-2">
            <Link to="/o/$organizationId/settings/members" params={{ organizationId }}>
              {m.organization_members_link()}
            </Link>
          </p>
          {/* Keyed by the number of reloads, so the field shows the name the page was reloaded
              with and a saved name keeps its confirmation. */}
          <RenameForm
            key={reloads}
            organization={organization}
            onReload={async () => {
              await queryClient.refetchQueries({
                queryKey: organizationOptions(organizationId).queryKey,
              });
              setReloads((count) => count + 1);
            }}
          />
          <LeaveOrganization organizationId={organizationId} />
          {organization.role === "owner" && <DeleteOrganization organizationId={organizationId} />}
        </>
      )}
    </>
  );
}

export function OrganizationSettingsPage() {
  const { organizationId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.organization_settings_title()}>
      {() => (organizationId === undefined ? null : <General organizationId={organizationId} />)}
    </AccountPageFrame>
  );
}
