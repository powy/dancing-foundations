import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { queryOptions, useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { HomeLink } from "@/components/home-link";
import { Button } from "@/components/ui/button";
import { useAccount } from "@/components/use-account";
import { type InvitationSeenResponse, invitationAccept, invitationLookup } from "@/lib/api";
import { m } from "@/lib/paraglide/messages";
import { roleName } from "./members-page";

// What a link offers: the invitation, or the fact that the link cannot be used (ADR-0091).
type Seen = { kind: "seen"; invitation: InvitationSeenResponse } | { kind: "invalid_link" };

async function lookup(token: string): Promise<Seen> {
  const { data, response } = await invitationLookup({ body: { token } });
  if (data !== undefined) {
    return { kind: "seen", invitation: data };
  }
  if (response?.status === 400 || response?.status === 422) {
    return { kind: "invalid_link" };
  }
  throw new Error("unexpected answer");
}

const linkOptions = (token: string) =>
  queryOptions({
    queryKey: ["invitation-link", token],
    queryFn: () => lookup(token),
    // A link is read once, never refreshed behind the person's back.
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });

type Accepted =
  | { kind: "accepted"; organizationId: string }
  | { kind: "invalid_link" }
  | { kind: "other_address" }
  | { kind: "already_member" };

async function accept(token: string): Promise<Accepted> {
  const { data, response } = await invitationAccept({ body: { token } });
  if (data !== undefined) {
    return { kind: "accepted", organizationId: data.organization_id };
  }
  switch (response?.status) {
    case 400:
      return { kind: "invalid_link" };
    case 403:
      return { kind: "other_address" };
    case 409:
      return { kind: "already_member" };
    default:
      throw new Error("unexpected answer");
  }
}

// The token is in the fragment, which a browser never sends to a server (ADR-0050).
export function invitationTokenOfFragment(fragment: string): string | undefined {
  const token = new URLSearchParams(fragment.replace(/^#/, "")).get("token");
  return token === null || token === "" ? undefined : token;
}

export function InvitationPage() {
  const [token] = useState(() => invitationTokenOfFragment(window.location.hash));
  const navigate = useNavigate();
  const account = useAccount();
  const seen = useQuery({ ...linkOptions(token ?? ""), enabled: token !== undefined });
  const acceptance = useMutation({
    mutationFn: () => accept(token ?? ""),
    onSuccess: (result) => {
      if (result.kind === "accepted") {
        void navigate({
          to: "/o/$organizationId/settings",
          params: { organizationId: result.organizationId },
        });
      }
    },
  });

  // The link stays out of the address bar and the history once read.
  useEffect(() => {
    if (window.location.hash !== "") {
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }, []);

  const result = acceptance.data;
  const invalid =
    token === undefined || seen.data?.kind === "invalid_link" || result?.kind === "invalid_link";
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="text-xl font-semibold">{m.invitation_title()}</h1>
      {invalid && (
        <p role="alert" className="mt-4">
          {token === undefined ? m.invitation_missing_link() : m.invitation_invalid_link()}
        </p>
      )}
      {!invalid && (seen.isPending || account.isPending) && (
        <p className="mt-4">{m.accounts_loading()}</p>
      )}
      {!invalid && (seen.isError || account.isError) && (
        <p role="alert" className="mt-4">
          {m.accounts_failed()}
        </p>
      )}
      {!invalid && seen.data?.kind === "seen" && account.data !== undefined && (
        <>
          <p className="mt-4">
            {m.invitation_offer({
              organization: seen.data.invitation.organization_name,
              role: roleName(seen.data.invitation.role),
              email: seen.data.invitation.email,
            })}
          </p>
          {account.data.kind === "signed_out" ? (
            <p role="status" className="mt-4">
              <ParaglideMessage
                message={m.invitation_signed_out}
                markup={{ link: ({ children }) => <Link to="/sign-in">{children}</Link> }}
              />
            </p>
          ) : (
            <>
              {result?.kind === "other_address" && (
                <p role="alert" className="mt-2">
                  {m.invitation_other_address({ email: seen.data.invitation.email })}
                </p>
              )}
              {result?.kind === "already_member" && (
                <p role="alert" className="mt-2">
                  {m.invitation_already_member()}
                </p>
              )}
              {acceptance.isError && (
                <p role="alert" className="mt-2">
                  {m.accounts_failed()}
                </p>
              )}
              <Button
                type="button"
                className="mt-4"
                disabled={acceptance.isPending}
                onClick={() => acceptance.mutate()}
              >
                {m.invitation_accept()}
              </Button>
            </>
          )}
        </>
      )}
      <HomeLink />
    </main>
  );
}
