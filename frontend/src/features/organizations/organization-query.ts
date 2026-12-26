import { queryOptions } from "@tanstack/react-query";
import { type OrganizationResponse, organizationGet } from "@/lib/api";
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

export const organizationOptions = (organizationId: string) =>
  queryOptions({ queryKey: organizationKey(organizationId), queryFn: () => read(organizationId) });
