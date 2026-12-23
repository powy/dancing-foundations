// The keys of what the organization pages read, written once: the pages that change who belongs
// to an organization or what a role may do invalidate or forget them.
export const organizationKey = (organizationId: string) =>
  ["organization", organizationId] as const;

// Both lists of the members page sit under one scope.
export const membersScope = (organizationId: string) =>
  ["organization-members", organizationId] as const;
