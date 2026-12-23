import {
  infiniteQueryOptions,
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import {
  type InvitationListItem,
  type InvitationPage,
  type MemberListItem,
  type MemberPage,
  organizationInvitationCreate,
  organizationInvitationList,
  organizationInvitationResend,
  organizationInvitationRevoke,
  organizationMemberList,
  organizationMemberRemove,
  organizationMemberUpdate,
  type Role,
} from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";
import { getLocale } from "@/lib/paraglide/runtime";
import { membersScope, organizationKey } from "./organization-keys";

// What reading a page came to: a refusal is a value, a failure is thrown (ADR-0091).
type Read<Page> = { kind: "page"; page: Page } | { kind: "not_found" } | { kind: "not_allowed" };

function refusal(status: number | undefined): Read<never> {
  if (status === 404) {
    return { kind: "not_found" };
  }
  if (status === 403) {
    return { kind: "not_allowed" };
  }
  throw new Error("unexpected answer");
}

async function readMembers(organizationId: string, cursor: string | undefined) {
  const { data, response } = await organizationMemberList({
    path: { organization_id: organizationId },
    query: cursor === undefined ? {} : { cursor },
  });
  return data === undefined ? refusal(response?.status) : { kind: "page" as const, page: data };
}

async function readInvitations(organizationId: string, cursor: string | undefined) {
  const { data, response } = await organizationInvitationList({
    path: { organization_id: organizationId },
    query: cursor === undefined ? {} : { cursor },
  });
  return data === undefined ? refusal(response?.status) : { kind: "page" as const, page: data };
}

const membersOptions = (organizationId: string) =>
  infiniteQueryOptions({
    queryKey: [...membersScope(organizationId), "members"],
    queryFn: ({ pageParam }): Promise<Read<MemberPage>> => readMembers(organizationId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.kind === "page" ? (last.page.next_cursor ?? undefined) : undefined,
  });

const invitationsOptions = (organizationId: string) =>
  infiniteQueryOptions({
    queryKey: [...membersScope(organizationId), "invitations"],
    queryFn: ({ pageParam }): Promise<Read<InvitationPage>> =>
      readInvitations(organizationId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.kind === "page" ? (last.page.next_cursor ?? undefined) : undefined,
  });

export function roleName(role: Role): string {
  switch (role) {
    case "owner":
      return m.organization_role_owner();
    case "admin":
      return m.organization_role_admin();
    case "member":
      return m.organization_role_member();
  }
}

function instant(value: string): string {
  return new Intl.DateTimeFormat(getLocale(), { dateStyle: "medium" }).format(new Date(value));
}

// What an action on a member or an invitation came to; a refusal is a value (ADR-0091).
type Done =
  | { kind: "done" }
  | { kind: "refused"; reason: "not_allowed" | "last_owner" | "gone" | "too_many" };

function outcome(status: number | undefined): Done {
  switch (status) {
    case 200:
    case 201:
    case 204:
      return { kind: "done" };
    case 403:
      return { kind: "refused", reason: "not_allowed" };
    case 409:
      return { kind: "refused", reason: "last_owner" };
    case 404:
      return { kind: "refused", reason: "gone" };
    case 429:
      return { kind: "refused", reason: "too_many" };
    default:
      throw new Error("unexpected answer");
  }
}

function refusalText(done: Done | undefined): string | undefined {
  if (done?.kind !== "refused") {
    return undefined;
  }
  switch (done.reason) {
    case "not_allowed":
      return m.members_not_allowed();
    case "last_owner":
      return m.members_last_owner();
    case "gone":
      return m.members_gone();
    case "too_many":
      return m.members_invite_too_many();
  }
}

function MemberRow({
  organizationId,
  member,
  onChanged,
}: {
  organizationId: string;
  member: MemberListItem;
  onChanged: () => Promise<void>;
}) {
  const change = useMutation({
    mutationFn: async (role: Role): Promise<Done> => {
      const { response } = await organizationMemberUpdate({
        path: { organization_id: organizationId, account_id: member.account_id },
        body: { role },
      });
      return outcome(response?.status);
    },
    onSuccess: onChanged,
  });
  const remove = useMutation({
    mutationFn: async (): Promise<Done> => {
      const { response } = await organizationMemberRemove({
        path: { organization_id: organizationId, account_id: member.account_id },
      });
      return outcome(response?.status);
    },
    onSuccess: onChanged,
  });
  const who = member.display_name ?? member.email ?? m.activity_actor_account();
  const roles = member.can_change_role_to.filter((role) => role !== member.role);
  const refused = refusalText(change.data) ?? refusalText(remove.data);
  return (
    <li className="mt-4 border-b pb-3">
      <p>
        <strong>{who}</strong>
        {member.display_name !== null && member.email !== null && <> ({member.email})</>}
      </p>
      <p className="text-sm">
        {m.members_role_and_joined({
          role: roleName(member.role),
          joined: instant(member.joined_at),
        })}
      </p>
      {roles.length > 0 && (
        <div className="mt-2 flex items-center gap-2">
          <label htmlFor={`role-${member.account_id}`} className="text-sm">
            {m.members_change_role_label({ who })}
          </label>
          <select
            id={`role-${member.account_id}`}
            className="h-9 rounded-md border border-neutral-300 px-2"
            value={member.role}
            disabled={change.isPending}
            onChange={(event) => change.mutate(event.target.value as Role)}
          >
            <option value={member.role}>{roleName(member.role)}</option>
            {roles.map((role) => (
              <option key={role} value={role}>
                {roleName(role)}
              </option>
            ))}
          </select>
        </div>
      )}
      {member.can_remove && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="mt-2"
          disabled={remove.isPending}
          aria-label={m.members_remove_label({ who })}
          onClick={() => remove.mutate()}
        >
          {m.members_remove()}
        </Button>
      )}
      {refused !== undefined && (
        <p role="alert" className="mt-2">
          {refused}
        </p>
      )}
      {(change.isError || remove.isError) && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </li>
  );
}

function InvitationRow({
  organizationId,
  invitation,
  onChanged,
}: {
  organizationId: string;
  invitation: InvitationListItem;
  onChanged: () => Promise<void>;
}) {
  // The same key until a sending succeeds: a resend retried after a dropped connection gets the
  // first answer and sends no second email (ADR-0068); the next deliberate resend has a new key.
  const [key, setKey] = useState(() => crypto.randomUUID());
  const resend = useMutation({
    mutationFn: async (): Promise<Done> => {
      const { response } = await organizationInvitationResend({
        path: { organization_id: organizationId, invitation_id: invitation.id },
        headers: { "Idempotency-Key": key },
      });
      // A resend knows no last owner: its only `409` is the same key still being answered.
      if (response?.status === 409) {
        throw new Error("unexpected answer");
      }
      return outcome(response?.status);
    },
    onSuccess: async (result) => {
      if (result.kind === "done") {
        setKey(crypto.randomUUID());
      }
      await onChanged();
    },
  });
  const revoke = useMutation({
    mutationFn: async (): Promise<Done> => {
      const { response } = await organizationInvitationRevoke({
        path: { organization_id: organizationId, invitation_id: invitation.id },
      });
      return outcome(response?.status);
    },
    onSuccess: onChanged,
  });
  const refused = refusalText(resend.data) ?? refusalText(revoke.data);
  return (
    <li className="mt-4 border-b pb-3">
      <p>
        <strong>{invitation.email}</strong>
      </p>
      <p className="text-sm">
        {invitation.expired
          ? m.members_invitation_expired({
              role: roleName(invitation.role),
              date: instant(invitation.expires_at),
            })
          : m.members_invitation_open({
              role: roleName(invitation.role),
              date: instant(invitation.expires_at),
            })}
      </p>
      {invitation.can_manage && (
        <div className="mt-2 flex gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={resend.isPending}
            aria-label={m.members_resend_label({ email: invitation.email })}
            onClick={() => resend.mutate()}
          >
            {m.members_resend()}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={revoke.isPending}
            aria-label={m.members_revoke_label({ email: invitation.email })}
            onClick={() => revoke.mutate()}
          >
            {m.members_revoke()}
          </Button>
        </div>
      )}
      {resend.data?.kind === "done" && (
        <p role="status" className="mt-2">
          {m.members_resent()}
        </p>
      )}
      {refused !== undefined && (
        <p role="alert" className="mt-2">
          {refused}
        </p>
      )}
      {(resend.isError || revoke.isError) && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </li>
  );
}

type Invited = "sent" | "invalid_email" | "not_allowed" | "already_invited" | "too_many";

// A request sent again with its key gets the first answer and sends no second email (ADR-0068).
async function invite(
  organizationId: string,
  key: string,
  email: string,
  role: Role,
): Promise<Invited> {
  const language = emailLanguage();
  const { error, response } = await organizationInvitationCreate({
    path: { organization_id: organizationId },
    body: { email, role, ...(language === undefined ? {} : { language }) },
    headers: { "Idempotency-Key": key },
  });
  switch (response?.status) {
    case 201:
      return "sent";
    case 422:
      return "invalid_email";
    case 403:
      return "not_allowed";
    case 409:
      // The other `409` is the same key still being answered: not an invitation's refusal.
      if (error?.code === "conflict") {
        return "already_invited";
      }
      throw new Error("unexpected answer");
    case 429:
      return "too_many";
    default:
      throw new Error("unexpected answer");
  }
}

function InviteForm({
  organizationId,
  roles,
  onSent,
}: {
  organizationId: string;
  roles: ReadonlyArray<Role>;
  onSent: () => Promise<void>;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>(
    roles.includes("member") ? "member" : (roles.at(-1) ?? "member"),
  );
  // One key per invitation: the same one when the form is sent again unchanged, a new one once a
  // field changed or the invitation was sent, since the key of another body is refused.
  const [key, setKey] = useState(() => crypto.randomUUID());
  const renewKey = () => setKey(crypto.randomUUID());
  const sending = useMutation({
    mutationFn: (input: { email: string; role: Role }) =>
      invite(organizationId, key, input.email, input.role),
    onSuccess: async (result) => {
      if (result === "sent") {
        setEmail("");
        renewKey();
        await onSent();
      }
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    sending.mutate({ email, role });
  }

  const result = sending.data;
  return (
    <form onSubmit={submit} noValidate>
      <TextField
        id="invite-email"
        type="email"
        autoComplete="off"
        required
        label={m.members_invite_email_label()}
        value={email}
        onChange={(event) => {
          setEmail(event.target.value);
          renewKey();
        }}
      />
      <div className="mt-4 flex flex-col gap-1">
        <label htmlFor="invite-role" className="text-sm font-medium">
          {m.members_invite_role_label()}
        </label>
        <select
          id="invite-role"
          className="h-9 rounded-md border border-neutral-300 px-2"
          value={role}
          onChange={(event) => {
            setRole(event.target.value as Role);
            renewKey();
          }}
        >
          {roles.map((choice) => (
            <option key={choice} value={choice}>
              {roleName(choice)}
            </option>
          ))}
        </select>
      </div>
      {result === "sent" && (
        <p role="status" className="mt-2">
          {m.members_invite_sent()}
        </p>
      )}
      {result === "invalid_email" && (
        <p role="alert" className="mt-2">
          {m.members_invite_invalid()}
        </p>
      )}
      {result === "not_allowed" && (
        <p role="alert" className="mt-2">
          {m.members_not_allowed()}
        </p>
      )}
      {result === "already_invited" && (
        <p role="alert" className="mt-2">
          {m.members_invite_conflict()}
        </p>
      )}
      {result === "too_many" && (
        <p role="alert" className="mt-2">
          {m.members_invite_too_many()}
        </p>
      )}
      {sending.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
      <Button type="submit" className="mt-4" disabled={sending.isPending}>
        {m.members_invite_submit()}
      </Button>
    </form>
  );
}

function Members({ organizationId }: { organizationId: string }) {
  const queryClient = useQueryClient();
  const members = useInfiniteQuery(membersOptions(organizationId));
  const first = members.data?.pages[0];
  // The list of invitations is the API's to refuse: an account that may not see it is not asked.
  const mayInvite = first?.kind === "page" && first.page.can_invite_roles.length > 0;
  const invitations = useInfiniteQuery({
    ...invitationsOptions(organizationId),
    enabled: mayInvite,
  });
  // The caller's own role may have changed: the general page is read again as well.
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: membersScope(organizationId) });
    await queryClient.invalidateQueries({ queryKey: organizationKey(organizationId) });
  };

  if (members.isPending) {
    return <p className="mt-4">{m.accounts_loading()}</p>;
  }
  if (members.isError || first === undefined) {
    return (
      <p role="alert" className="mt-4">
        {m.accounts_failed()}
      </p>
    );
  }
  if (first.kind !== "page") {
    return (
      <p role="alert" className="mt-4">
        {first.kind === "not_found" ? m.organization_not_found() : m.members_not_allowed()}
      </p>
    );
  }
  const pages = members.data.pages.flatMap((entry) => (entry.kind === "page" ? [entry.page] : []));
  const rows = pages.flatMap((entry) => entry.items);
  const invited = (invitations.data?.pages ?? []).flatMap((entry) =>
    entry.kind === "page" ? entry.page.items : [],
  );
  return (
    <>
      <p className="mt-2">{m.organization_role({ role: roleName(first.page.role) })}</p>
      <h2 className="mt-6 text-lg font-semibold">{m.members_heading()}</h2>
      <ul>
        {rows.map((member) => (
          <MemberRow
            key={member.account_id}
            organizationId={organizationId}
            member={member}
            onChanged={refresh}
          />
        ))}
      </ul>
      {members.hasNextPage && (
        <Button
          type="button"
          variant="outline"
          className="mt-4"
          disabled={members.isFetchingNextPage}
          onClick={() => void members.fetchNextPage()}
        >
          {m.members_show_more()}
        </Button>
      )}
      {first.page.can_invite_roles.length > 0 && (
        <>
          <h2 className="mt-8 text-lg font-semibold">{m.members_invite_heading()}</h2>
          <InviteForm
            organizationId={organizationId}
            roles={first.page.can_invite_roles}
            onSent={refresh}
          />
        </>
      )}
      {mayInvite && invitations.isError && (
        <p role="alert" className="mt-4">
          {m.accounts_failed()}
        </p>
      )}
      {/* A disabled query keeps its data: a caller who demoted themselves no longer sees it. */}
      {mayInvite && invitations.data?.pages[0]?.kind === "page" && (
        <>
          <h2 className="mt-8 text-lg font-semibold">{m.members_invitations_heading()}</h2>
          {invited.length === 0 && <p className="mt-2">{m.members_invitations_empty()}</p>}
          <ul>
            {invited.map((invitation) => (
              <InvitationRow
                key={invitation.id}
                organizationId={organizationId}
                invitation={invitation}
                onChanged={refresh}
              />
            ))}
          </ul>
          {invitations.hasNextPage && (
            <Button
              type="button"
              variant="outline"
              className="mt-4"
              disabled={invitations.isFetchingNextPage}
              onClick={() => void invitations.fetchNextPage()}
            >
              {m.members_invitations_show_more()}
            </Button>
          )}
        </>
      )}
      <p className="mt-6">
        <Link to="/o/$organizationId/settings" params={{ organizationId }}>
          {m.members_back_link()}
        </Link>
      </p>
    </>
  );
}

export function MembersPage() {
  const { organizationId } = useParams({ strict: false });
  return (
    <AccountPageFrame title={m.members_title()}>
      {() => (organizationId === undefined ? null : <Members organizationId={organizationId} />)}
    </AccountPageFrame>
  );
}
