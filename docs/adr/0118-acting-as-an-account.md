# ADR-0118: Acting as an account: not built; operators see an account's situation and data through read-only operator screens; a read-only "view as" is the designed extension

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Priority:** P2 (adding it later is possible and changes nothing built before; the recommendation is clear)
- **Related:** spec decision BKO-D6

**What is decided.** Support often wants to "see what the person sees". ADR-0074 and ADR-0054 said impersonation is not provided, and that a project needing it makes it audited and visible to the account. With a complete backoffice, the question is asked again, with the three usual answers.

| Option | Pros | Cons |
| --- | --- | --- |
| **No impersonation in the scaffold. The backoffice shows an account's situation and its organizations' data with its own read-only screens (chosen)** | No path by which an operator's request is treated as the account's; every operator read and action is recorded as the operator's (ADR-0117); the public application, the mobile application and three backends have nothing to know about operators | The operator does not see the exact screen; a display bug is reproduced another way (a test account, a screenshot from the person) |
| Read-only "view as": the operator opens the public web application as the account, unable to change anything, with a banner | The exact screens, which answers "what does this person see" directly; the model products such as WorkOS and Clerk sell, and the one Pigment's engineering team describes | A second kind of public session in every backend; the public web application must show the banner and handle refused writes; reads that are themselves sensitive (a data export's download, an API key shown once) must be excluded one by one; a hand-over between the two origins; one mistake lets an operator act as someone else |
| Full impersonation: the operator acts as the account | Support can do anything "for" the person | Actions that the audit log attributes to the account, or to nobody clearly; the feature most abused in administration tools, the one the 2020 Twitter attackers used |

**Justification.** Most support questions are about state, not rendering: is a sign-up still pending, which organizations, why did the email not arrive, what does this organization contain. The generic read layer of ADR-0113 now answers the last one too: an operator opens an organization and reads its items, files and activity, as an operator, with an access event. What is left for "view as" is the rendering of a screen, which a test account reproduces. Against that small remainder stands the cost: a new kind of session in the public sign-in of three backends, changes in the web and mobile applications, and the kind of mistake that is hardest to see. So it waits for a project with a proven need, and the design is written down now so that project does not improvise it.

**The designed extension: read-only "view as".** Never the third option. A project that adds it writes its own record and builds all of the following:

1. **Off unless configured**, and a capability of its own (`accounts.view_as`), sensitive: a fresh second-factor proof and a reason at each start.
2. **A public session of its own kind**, naming both the account and the operator (an "on behalf of" field, as ADR-0077 foresees), 30 minutes at most, not renewable, opened by a single-use code passed from the backoffice's address to the public one. It is never a bearer token, in line with the operator API never accepting the bearer transport (ADR-0190), and never an "audience" of an operator session: operators are a separate identity (ADR-0116).
3. **Read-only enforced in one place.** For such a session every request whose method is not `GET` or `HEAD` is refused, before any route. This holds because the API never changes state on a `GET` (ADR-0018). A generic test calls every route with an unsafe method under such a session and expects the refusal, the counterpart of the non-member test of ADR-0054. With several backends that test is a case of the conformance suite (ADR-0124), and the new kind of session is an addition to the account authentication contract (ADR-0122, `contract/stored-formats.md`), not to the operator sign-in.
4. **Sensitive reads excluded** by an explicit list: downloading a data export, anything that shows a secret once, the list of sessions.
5. **Visible.** A banner that cannot be dismissed in the web application; the account sees "viewed by support" in its activity; start and end are audit events with the reason.
6. **Operators cannot be viewed as** (they are not accounts, ADR-0116), and an account being deleted or blocked cannot either.

The safeguards the public sources agree on are these: read-only by default enforced by middleware, a short session (30 to 60 minutes), the operator's identity carried in the session (the `act` idea of RFC 8693), a reason, an audit record and a visible frame.

**Depends on:** ADR-0018, ADR-0054, ADR-0074, ADR-0077, ADR-0113, ADR-0116, ADR-0117, ADR-0122, ADR-0124, ADR-0190.

## Sources

Checked on 2026-12-14.

- [Pigment engineering, "Impersonation Done Right"](https://engineering.pigment.com/2026/04/08/safe-user-impersonation/) (2026-04-08): read-only by default enforced by middleware with a tag on every endpoint, 30-minute sessions, the impersonator's identity in the token, audit log, a visible border, a restricted role
- [WorkOS, impersonation](https://workos.com/docs/user-management/impersonation): off by default, a reason required and logged, 60-minute expiry, `act` claim, a visual frame
- [Clerk, user impersonation](https://clerk.com/docs/guides/users/impersonation): single-use actor token, `act` claim, 30-minute default maximum
- [RFC 8693, OAuth 2.0 Token Exchange](https://www.rfc-editor.org/rfc/rfc8693.html): the `act` claim, and the difference between delegation and impersonation
- [NYDFS, Twitter Investigation Report](https://www.dfs.ny.gov/system/files/documents/2026/07/Twitter-Investigation-Report.pdf)
- Not verified: the impersonation documentation of Auth0 and Stytch.
