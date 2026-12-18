# feat(organizations): invite an address to an organization by email

- **Task ID:** 2026-12-16-1650Z_none_invitations
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 56 of 66 on build/services-and-roles, base feat/organization-roles
- **Feature flag:** none

## Context
An owner or an admin can invite an email address to an organization with a role (C11, ADR-0044, ADR-0045, ADR-0085). The invitation email goes through the outbox in the transaction of the request and holds a single-use link `{public_url}/invite#token=…`; only the hash of the token is stored, and the link expires after `APP_INVITATION_LIFETIME_SECONDS` (7 days). `POST /api/invitations/lookup` shows what a link offers and `POST /api/invitations/accept` makes the signed-in account a member, once, only if its address is the one invited and only while the sender may still invite that role, checked again under the organization's lock. An unknown, expired, revoked, used or no longer valid link is one `400 invalid_link`. Owners and admins can send an invitation again (new token, old link dead) and revoke it. Sending is limited per sender and organization and per sender across organizations. The `invitations` table has its migration, retention entry and column-level rights; the behavior cases `CONF-ORG-006` to `CONF-ORG-010` and `CASE-ORG-014` to `CASE-ORG-024`, the settings, the invitation email and its French text, the API document and the generated client come with it. The sender-agnostic parts of the email layout and of rate limiting moved to `platform/email/api.py` and `core/rate_limiting.py` so organizations can use them.

## Decisions made during the work
- To confirm: `POST /api/orgs/{organization_id}/invitations/{invitation_id}/resend` and no `Idempotency-Key` on create and resend. ADR-0068 marks an email sent to others as a creation where the key is required, but no key mechanism or table exists, and building one is a public contract of its own. A replayed create is already a `409` (one open invitation per address, a partial unique index); a replayed resend sends a second email and kills the first link. Making the key required takes two releases (optional first). Recorded in the agent-log and in the "not built" list of `AGENTS.md`. Alternative: build ADR-0068 first.
- To confirm: the list of pending invitations is not built (rule 9 needs the cursor pagination helper, which does not exist yet; the list of members waits for it too). Created invitations are returned with their identifier, which resend and revoke take. Alternative: an unpaginated list.
- To confirm: an account with another address gets `403 forbidden` when accepting, and an account already in the organization `409 conflict`; both leave the invitation open. The page learns which address the invitation is for from the lookup, which any holder of the link can call. Alternative: consume the invitation, or answer `invalid_link`.
- To confirm: inviting an address does not check whether an account or a member already has it, so the answer never says who has an account. A member invited anyway is refused at acceptance (`409`).
- To confirm: an open invitation past its time is closed (revoked) when the same address is invited again; before that it is a `409`. Resending an expired one revives it with a new time.
- To confirm: sending again makes the person who sends it the invitation's sender, so it holds while they may invite (C11, point 7); a demoted or removed sender's invitations die until someone with the right sends them again.
- To confirm: the role can be `owner` (an owner invites an owner; an admin cannot). Alternative: member and admin only.
- To confirm: the quotas are `APP_RATE_LIMIT_INVITATION_MAX` (30 per hour per sender and organization) and `APP_RATE_LIMIT_INVITATION_SENDER_MAX` (60 per hour per sender); the second was added after the review showed that creating organizations multiplied the first. A per-recipient quota (ADR-0085 allows it) is not built.
- To confirm: no release flag for the routes: they need a session and accounts come only from sign-up, itself behind `sign_up`. The frontend invitation page (`/invite#token=…`) is not built, so the link of the email leads nowhere until it is. Alternative: a flag of its own. Recorded in the agent-log.
- To confirm: instants in the answers are written with `format_instant` (RFC 3339, UTC, six digits) and typed `date-time`; no shared serializer existed. `core/logs.py` has its own function of the same name for a timestamp.
- To confirm: the sender's role is read under a shared lock on its membership; accepting takes the organization's lock first (ADR-0069), then the invitation, then the membership.
- To confirm: the email's subject never contains the organization's name (a subject is one line and a name is typed text); the body does. The footer is its own text, since the person has no account.
- Correction (2026-12-18): the conformance job failed on CONF-ORG-009 because the generated client never sends a body the contract refuses → the invalid bodies of that test now go through `plainFetch`, as in `conformance/auth/sign-in.test.ts`; the valid requests keep the generated client.

## Findings
- Two lock-wait tests (acceptance waits while the organization is held) pass even without the explicit organization lock: the foreign key of the membership insert and the shared lock on the sender's membership wait on the same row. The explicit lock stays, since ADR-0069 orders it, but the tests prove the wait and the state seen, not that this one call is needed.
- `accounts.email_verified_at` is `NOT NULL` in practice; the unverified branch of the acceptance is defensive and untested.

## Open points
- The frontend page for a link, and the members and invitations settings page, are not built.
- Audit events (`membership.invited`, `membership.invitation_accepted`), the purge of the invitations after 30 days and the removal of a sender's invitations at account deletion are for the items that build them; `invited_by` is indexed for that.
- A removed (not only demoted) sender is covered by the same query but has no test of its own; a resend counting against the quota has none either.
- `mise run conformance` and `mise run e2e` were not run here (they need the image build); `CONF-ORG-006` to `CONF-ORG-010` are typechecked only.
- Minor review notes left: `_message = layout_message` alias in `auth_emails.py`, `NO_STORE` defined in several places, `AccountView` is read with `read_account_view`.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test` (needs `mise run services:test`), `mise run check:schema`.
- The tests are `backend/tests/database/test_invitations.py` and `conformance/organizations/invitations.test.ts`.
- To verify on GitHub: the `conformance` job runs the new file against the image.

## Verification
- `mise run lint` and `mise run typecheck`: green. `mise run test`: 858 backend and 182 package tests passed, then the behavior-case coverage check. `mise run test:unit`, `mise run check:schema`: passed.
- Red-test gate: the tests were written with the code; the arbiter was not asked for them.
- Review: three reviewers (correctness, design, security) in one round. Accepted and fixed: the sending quota multiplied by creating organizations (a per-sender quota added with its test), the unused update right on `language`, the missing index on `invited_by`, the missing `depends_on` of the migration, the retention wording, the resend test that did not show another sender's resend, the missing conformance case for resending. Blocking finding on `Idempotency-Key`: the arbiter downgraded it to minor on the condition that the deferral is stated, which it is above. Minor, left: the items under "Open points".
- Correction check, `ci-check.sh`: CONF-ORG-009 passes; lint, typecheck, unit, web, database, schema, services, image and e2e jobs pass. Last line: `ci-check: FAILED: migrations compatibility conformance`. The remaining failures are not in this branch's files and were left, as the remark asks for nothing more: conformance CONF-ORG-002 (`organizations/creation.test.ts`) and CONF-ORG-005 (`organizations/roles.test.ts`) fail the same way (invalid bodies through the generated client), on the branches below this one; `migrations` is Squawk on the rate-limit counters migration of `packages/auth` (`INTEGER`); `compatibility` is `test_auth_tables.py` finding `rate_limit_counters` and `oidc_exchanges` of the package missing from main's expectations.
