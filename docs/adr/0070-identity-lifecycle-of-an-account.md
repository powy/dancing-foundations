# ADR-0070: Identity lifecycle of an account: re-authentication, linking, recovery, sign-up

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** Authentication and organizations

**The problem.** An account can sign in with a password, a consumer provider or a company's identity provider (ADR-0017). Several flows assumed a local password (the current password to change the email, for example), which an account that only ever signed in through a provider does not have. Re-authentication, linking and recovery are one decision because they depend on each other: linking requires re-authentication, and recovery relies on the account email that linking keeps separate from provider identifiers.

**1. Recent re-authentication before sensitive actions.** Changing the email, adding or removing a sign-in method, downloading the data export (C08) and deleting the account require an authentication less than a few minutes old (for example 10), the "sudo mode" pattern. The method depends on what the account has: its **password** if it has one; otherwise a real sign-in again at its **provider**, requested with OpenID Connect's `prompt=login` and `max_age`, and checked on return through the `auth_time` claim. The session records the time of its last re-authentication. A **one-time code sent to the verified account email** is the fallback when neither is available; it is weaker (whoever controls the email controls the account) and is not the primary method. **Passkeys** (WebAuthn) will join as a method when a project enables them; the model already allows it (`auth_factors`).

**As built, the emailed code (to be confirmed by the owner).** This is wider than the fallback above: every account without a password may ask for a code; the application does not first check that its provider is unavailable, which it cannot know. An account with a password is refused and keeps its password as its proof. The code has 8 digits, is used once, expires after 10 minutes by default, counts only in the session that asked for it and only while the account keeps the address it was sent to, and is replaced by the next one asked for. Asking and submitting are rate limited (ADR-0085).

**2. Linking sign-in methods.**

- A sign-in method is attached by **(issuer, subject)**, never by email. The account's **account email** is a separate field, `accounts.email`, owned and verified by the package (ADR-0072); the email a provider announces can change, or be unverified at the provider.
- **No automatic merge by email.** When someone signs in through a provider and the email matches an existing account not linked to that provider, the accounts are not merged; the page says: "An account exists with this email. Sign in with your usual method, then link this provider from your settings." Automatic merging was considered and rejected even when the provider reports the email as verified: the "nOAuth" case showed providers letting people change their email without verification, so automatic merging allowed account takeover.
- **Linking is explicit:** the signed-in account re-authenticates (point 1), then signs in at the new provider, so both sides are proven.
- **No list of trusted providers.** Merging automatically for providers declared trustworthy was the other option: it is smoother for a person who signed up with a password and returns through a provider, but an account's safety then depends on every trusted provider never making a mistake, and the list becomes a security setting each project must maintain. The cost of the chosen rule is one sign-in with the usual method before linking. A project that wants automatic merging for one provider decides it for itself, knowing the risk.
- **Test.** A new provider sign-in method that announces the email of an existing account can neither enter that account nor attach to it, including from a provider the project considers trustworthy.
- **The last usable sign-in method cannot be removed:** an account always keeps at least one, the password counting as one.
- **An account without a password can add one** through a link sent to its verified account email, like a password reset.

**3. Recovery.**

- The baseline recovery path is the **verified account email**: a link sets a new password, including for an account that only used a provider and lost access to it (deleted provider account, left the company).
- Accepted consequence: whoever controls the email controls the account, the norm for consumer applications. Two-factor authentication, already allowed by the model (`auth_factors`), is the stronger protection a project enables when it needs it.
- **Company accounts are the exception:** when an organization requires its own identity provider, email recovery is disabled for its members, since the company decides who has access. This is a per-organization option, enabled when a project adds company SSO.

**4. Sign-up: no account before its address is verified.** C02 used to create the account at once and let it be used unverified. That left four gaps: someone could sign up with another person's address and block its owner (squatting); the owner could later end up in an account prepared by someone who still knows its password; "address already in use" at sign-up revealed who has an account; and accounts never verified stayed forever.

| Option | Pros | Cons |
| --- | --- | --- |
| **No account before verification; the email first, the password after (chosen)** | Only the owner of an address can create its account, so squatting and the prepared account cannot exist; every account has a verified address, so there is no unverified mode anywhere; nothing sensitive is stored for an unverified address and no password is hashed for a stranger; sign-up always gives the same answer; a pending request simply expires | One email to open before the first use |
| No account before verification; the password typed at sign-up and kept until then | The same guarantees; one page less after the link | A password hash is stored for an address that may not belong to the person, and anyone can trigger the costly hashing (ADR-0019) by submitting the form |
| Account at once; an unverified account gives way when someone proves the address | Immediate access | More rules to build and test: deleting an account that another person was using; the unverified mode stays everywhere |
| Only a verified account reserves an address; several unverified accounts may claim it (the review's proposal) | Immediate access | Several accounts with one address, with no rule for which one signs in; the most rules of all |

- **Uniqueness.** An email address belongs to at most one account, compared without regard to case. Since every account's address is verified, the unique constraint needs no condition.
- **The pending request** is a row of `auth_tokens` (ADR-0017): the address, the hashed token, its expiry, and the interface language for the email. It holds no password. It is purged like any expired token (ADR-0079).
- **The "choose your password" page** is shared with the password reset and with an account that adds a password (point 2).
- **Sign-up through an external provider follows the same rule.** The first arrival of an unknown sign-in method sends the link to the address the provider announces; using the link creates the account with that sign-in method attached. Later sign-ins through the provider need no email. A provider's word is not enough to create an account, for the reason given in point 2: an address counts only when verified by our own link. Creating the account at once when the provider reports the address as verified was the alternative, rejected as the default because it needs the list of trusted providers that point 2 refuses.
- **As built (owner, 2026-12-24).** Two points are stricter than the text above. The link is sent only when the provider says the announced address is verified (`email_verified` is `true`) and the address is well formed: otherwise a provider could make the application write to any address; such a return is refused like any other. And when an account already has the address, the sentence of point 2 goes to that address by email, not on the page: the person sees the same "check your email" page in both cases, so the page does not reveal who has an account, as for sign-up. Nothing is attached and nobody is signed in either way (`CASE-AUTH-027`, `CONF-AUTH-047`).
- **Possible evolution, not built.** A project may later declare providers whose verified addresses are accepted for new accounts only, never for linking to an existing account. It would keep the safe default and make the single click an explicit choice of that project.
- **Tests.** Sign-up with the address of an existing account gives the same answer and creates nothing; a pending request cannot sign in; two requests for one address create one account, by the first link used; a provider sign-in method announcing an unknown address gets no account before the link is used.

**Impact on Default Content.** C02 re-authenticates by the available method instead of always asking for the current password, adds a "Sign-in methods" settings page, and shows the message for an existing email.

**Depends on:** ADR-0017, ADR-0018, ADR-0044, ADR-0046.

## Sources

- [OpenID Connect Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html)
- [GitHub, sudo mode](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/sudo-mode)
- [Descope, nOAuth](https://www.descope.com/blog/post/noauth)
