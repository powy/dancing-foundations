import { infiniteQueryOptions, useInfiniteQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { AccountPageFrame } from "@/components/account-page-frame";
import { Button } from "@/components/ui/button";
import { type ActivityEvent, organizationActivityList, type ActivityPage as Page } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { getLocale } from "@/lib/paraglide/runtime";

// What reading a page of activity came to: a refusal is a value, a failure is thrown (ADR-0091).
type Read = { kind: "page"; page: Page } | { kind: "not_found" } | { kind: "not_allowed" };

async function read(organizationId: string, cursor: string | undefined): Promise<Read> {
  const { data, response } = await organizationActivityList({
    path: { organization_id: organizationId },
    query: cursor === undefined ? {} : { cursor },
  });
  if (data !== undefined) {
    return { kind: "page", page: data };
  }
  if (response?.status === 404) {
    return { kind: "not_found" };
  }
  if (response?.status === 403) {
    return { kind: "not_allowed" };
  }
  throw new Error("unexpected answer");
}

function roleOf(event: ActivityEvent, key: string): string | undefined {
  const value = event.details[key];
  switch (value) {
    case "owner":
      return m.organization_role_owner();
    case "admin":
      return m.organization_role_admin();
    case "member":
      return m.organization_role_member();
    default:
      return undefined;
  }
}

// The sentence of an action. A code this version does not know is shown as its code, so a newer
// API never breaks the page.
function describe(event: ActivityEvent, actor: string, byYou: boolean): string {
  const role = roleOf(event, "role") ?? "";
  switch (event.action) {
    case "organization.created":
      return byYou
        ? m.activity_organization_created_you()
        : m.activity_organization_created({ actor });
    case "organization.renamed":
      return byYou
        ? m.activity_organization_renamed_you()
        : m.activity_organization_renamed({ actor });
    case "membership.invited":
      return byYou
        ? m.activity_membership_invited_you({ role })
        : m.activity_membership_invited({ actor, role });
    case "membership.invitation_accepted":
      return byYou
        ? m.activity_membership_invitation_accepted_you({ role })
        : m.activity_membership_invitation_accepted({ actor, role });
    case "membership.invitation_resent":
      return byYou
        ? m.activity_membership_invitation_resent_you({ role })
        : m.activity_membership_invitation_resent({ actor, role });
    case "membership.invitation_revoked":
      return byYou
        ? m.activity_membership_invitation_revoked_you({ role })
        : m.activity_membership_invitation_revoked({ actor, role });
    case "membership.role_changed":
      return byYou
        ? m.activity_membership_role_changed_you({
            previous: roleOf(event, "previous_role") ?? "",
            role,
          })
        : m.activity_membership_role_changed({
            actor,
            previous: roleOf(event, "previous_role") ?? "",
            role,
          });
    case "membership.removed":
      return byYou
        ? m.activity_membership_removed_you({ role })
        : m.activity_membership_removed({ actor, role });
    case "membership.left":
      return byYou
        ? m.activity_membership_left_you({ role })
        : m.activity_membership_left({ actor, role });
    case "export.requested":
      return byYou ? m.activity_export_requested_you() : m.activity_export_requested({ actor });
    case "export.completed":
      return byYou ? m.activity_export_completed_you() : m.activity_export_completed({ actor });
    case "export.failed":
      return byYou ? m.activity_export_failed_you() : m.activity_export_failed({ actor });
    default:
      return byYou
        ? m.activity_unknown_action_you({ action: event.action })
        : m.activity_unknown_action({ actor, action: event.action });
  }
}

// The log keeps identifiers, not names, and an actor may have been deleted since.
function actorName(event: ActivityEvent): string {
  switch (event.actor_type) {
    case "account":
      return m.activity_actor_account();
    case "operator":
      return m.activity_actor_operator();
    default:
      return m.activity_actor_system();
  }
}

function formatInstant(instant: string): string {
  return new Intl.DateTimeFormat(getLocale(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(instant),
  );
}

const activityOptions = (organizationId: string) =>
  infiniteQueryOptions({
    queryKey: ["organization-activity", organizationId],
    queryFn: ({ pageParam }) => read(organizationId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.kind === "page" ? (last.page.next_cursor ?? undefined) : undefined,
  });

function Events({ organizationId, accountId }: { organizationId: string; accountId: string }) {
  const reading = useInfiniteQuery(activityOptions(organizationId));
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
  const first = reading.data.pages[0];
  if (first?.kind === "not_found") {
    return (
      <p role="alert" className="mt-4">
        {m.organization_not_found()}
      </p>
    );
  }
  if (first?.kind === "not_allowed") {
    return (
      <p role="alert" className="mt-4">
        {m.activity_not_allowed()}
      </p>
    );
  }
  const events = reading.data.pages.flatMap((page) =>
    page.kind === "page" ? page.page.items : [],
  );
  if (events.length === 0) {
    return <p className="mt-4">{m.activity_empty()}</p>;
  }
  return (
    <>
      <ul className="mt-4 space-y-3">
        {events.map((event) => (
          <li key={event.id}>
            <time dateTime={event.occurred_at} className="block text-sm text-muted-foreground">
              {formatInstant(event.occurred_at)}
            </time>
            {describe(
              event,
              actorName(event),
              event.actor_type === "account" && event.actor_id === accountId,
            )}
          </li>
        ))}
      </ul>
      {reading.hasNextPage && (
        <Button
          type="button"
          variant="outline"
          className="mt-4"
          disabled={reading.isFetchingNextPage}
          onClick={() => void reading.fetchNextPage()}
        >
          {m.activity_load_more()}
        </Button>
      )}
    </>
  );
}

export function ActivityPage() {
  const { organizationId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.activity_title()}>
      {(account) =>
        organizationId === undefined ? null : (
          <>
            <p className="mt-2">
              <Link to="/o/$organizationId/settings" params={{ organizationId }}>
                {m.activity_back()}
              </Link>
            </p>
            <Events organizationId={organizationId} accountId={account.id} />
          </>
        )
      }
    </AccountPageFrame>
  );
}
