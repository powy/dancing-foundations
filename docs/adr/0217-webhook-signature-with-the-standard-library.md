# ADR-0217: The Standard Webhooks signature is checked with the standard library

- **Status:** Proposed
- **Date:** 2026-12-23
- **Topic:** External services
- **Related:** amends ADR-0066 (rule 2, which prefers the provider's own library); ADR-0041, ADR-0078

## Context

ADR-0066 asks for the provider's documented signature scheme, "with the provider's own library when it exists", and names the Svix library for the email provider's delivery events. Resend signs through Svix, whose scheme is Standard Webhooks with `svix-` header names: an HMAC-SHA256 of `id.timestamp.body` under a base64 secret, a timestamp to compare with the clock, and one or more signatures. The Svix package is the client of the whole Svix service; the application needs only its signature check.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **The standard library (chosen)** | No new runtime dependency to scan, license and update; one module for every provider that follows Standard Webhooks, under either header prefix; the clock and the keys are arguments, so every refusal is a unit test; the number of signatures read is bounded | Security code the project owns: a mistake in it is the project's |
| The Svix library, as ADR-0066 says | Maintained by the scheme's authors | A client of a whole service for one function |

## Decision

- `core/webhook_signature.py` checks the Standard Webhooks scheme with `hmac`, `hashlib` and `base64`, as pure functions.
- A test holds the example published in the Svix documentation: its secret, its message and its signature, not produced by the module.
- A provider that signs with another scheme follows ADR-0066 rule 2 unchanged: its own library when it exists.

## Consequences

The rest of ADR-0066 stands. A change of the Standard Webhooks specification (a new signature version) has to be followed by hand; a signature of an unknown version is refused, never accepted.

**Depends on:** ADR-0066.

## Sources

- [Standard Webhooks](https://www.standardwebhooks.com/)
- [Svix, verifying payloads manually](https://docs.svix.com/receiving/verifying-payloads/how-manual)
- [Resend, verify webhook requests](https://resend.com/docs/webhooks/verify-webhooks-requests)
