# ADR-0085: Rate limiting: counters in PostgreSQL, behind a small interface

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** Authentication and organizations

*Reviewed by a second opinion, which accepted the choice for these targeted operations and asked for four rules to be written (the windows and their boundary effect, the commit before the refusal, the behavior when the limiter is unavailable, a bound on the number of keys). It also corrected several statements: a fingerprint of an email address is still personal data; the cost ratio with password hashing was not measured; keys differ per operation; minimum values alone are not enough; absolute claims about libraries and host protections were removed.*

**What is decided.** Rate limiting refuses requests when the same source sends too many in a short time. It is required on sign-in, sign-up, password reset and verification resend (C02), on re-authentication by an emailed code (ADR-0070), on invitations (C11) and on repeated "not found" answers (ADR-0054), and it must run before password hashing (ADR-0019). No record said where the counts are kept. The memory of the running program does not work: production runs several copies of the application, each with its own memory, so a limit of 5 becomes 5 per copy.

| Option | Pros | Cons |
| --- | --- | --- |
| **Counters in PostgreSQL (chosen)** | Shared by every copy of the application; no new service; tested like the rest; consistent with the register's use of PostgreSQL for the queue and the sessions | One small write per attempt, including refused ones; contention when many attempts change the same counter; written in-house, as a small component |
| Counters in memory, with a library | No code to write | The real limit is multiplied by the number of copies and resets at each restart |
| Redis, with a library | The usual solution at high traffic; libraries exist | A new service to run, secure and monitor in every environment; the register has no Redis by design |
| The host's own protection only | Stops a flood before it reaches the application | Usually knows addresses, not accounts; what it can do differs per host (ADR-0040), so the foundation cannot guarantee or test one behavior |

**Justification.**

- **Safe by default, faster when a measurement asks for it** (the principle of ADR-0009). The default is correct with any number of copies and adds nothing to operate. Its cost is a write per attempt.
- **For targeted operations only.** The limiter protects the operations listed above. It is not applied to every HTTP request: a database write per request would make the limiter itself a source of overload. Protection against large volumes belongs in front of the application (proxy, host or CDN).
- **Two openings for a project with heavy traffic.** The counters sit behind a small storage interface (consume one unit of a quota; receive a decision and a delay before retrying), so a project can move them to Redis without touching the callers. It is an interface, not a framework. The host's protection is recommended as a first barrier in addition (ADR-0040); the application's limiter remains the one that is tested and guaranteed.
- **Cost, stated without a number.** One attempt costs one short statement and one commit. Password hashing is slow and memory-hungry by design (ADR-0019), so refusing before it is the cheaper path, but the ratio is not measured in this register. It is measured when the limiter is built, and a large flood still reaches the database: that is what the host's protection is for.

**Rules.**

1. **One table, one atomic statement.** A row holds a key, the start of a window and a count. An attempt inserts the row or adds one to it and returns the new count, in a single statement (ADR-0069). The table belongs to the authentication package and is created by its migration series (ADR-0011).
2. **Fixed windows, with their boundary effect accepted.** Time is cut into windows of a fixed length per limit (for example 15 minutes), computed from the database's clock so that every copy agrees. This is a deliberate exception to the single clock helper, `utc_now()` (ADR-0047). A fixed window lets up to twice the limit pass around a boundary: 5 attempts at the end of one window and 5 at the start of the next. This is accepted, and the limits are chosen knowing it. A sensitive operation may declare two windows, a short one against bursts and a longer one against repeated attempts. Because a window ends at a fixed time, a refused attempt never pushes back the moment the limit lifts, and no block is permanent. A sliding window removes the effect at the price of more rows or more arithmetic per attempt; it was considered and not kept.
3. **The count is committed before any answer.** The limiter runs in its own short unit-of-work block (ADR-0009), before the block that does the work, and that block commits before the request continues or is refused. Two consequences: a failed sign-in, whose own transaction is canceled, is still counted; and a refused attempt is counted too, so the refusal can never be sent while the count is lost. The error is raised only after the commit: a block that cancels on an exception would otherwise cancel the count at the very moment of the refusal. What is counted is every attempt that reaches the limiter, including those that will succeed, not only wrong passwords. The counters of one attempt are updated in a stable order of keys, to avoid deadlocks, and neither the limiter's transaction nor its connection is held while the password is hashed.
4. **Order.** The limiter runs before password hashing (ADR-0019). An unknown account still gets the dummy hash when the attempt is allowed.
5. **Keys.** Every key includes the kind of operation, so invitations cannot use up the sign-in quota. Each limit declares its own keys:
   - Sign-in: the client address, the submitted email, and the pair of both.
   - Password reset and verification resend: their own quotas, separate from sign-in. Exceeding them never locks the account.
   - Re-authentication by an emailed code: the client address and the account of the session, with one quota for asking for a code and another for submitting one. The caller is signed in to the account, so both limits answer `429` (rule 8): there is nothing to hide.
   - Invitations: the sender and the organization; the application may add the recipient and the address.
   - Repeated "not found" answers: the actor or address and a category of routes, never one key per random URL. This check happens after the answer is known, so it protects against the following requests.
   - The client address is an imperfect signal (shared networks, changing addresses); the limits per address are set with that in mind.
   - The submitted email is used normalized, never the account found: the limiter behaves the same whether the account exists or not.
   - It is stored as a keyed fingerprint (HMAC with a server secret), not as the address itself; a plain hash of an email address can be found again by trying candidate addresses. The secret is shared by every copy of the application and is not derived from any password. Rotating it changes every key, so the counters start again from zero: this is accepted and done outside an attack. This is pseudonymization, not anonymization: the fingerprint and the client address remain personal data. They are therefore kept for a short time, declared in the retention registry (ADR-0079), and never logged.
   - An IPv6 client is counted by its /64 prefix, since one client commonly controls a whole prefix.
6. **Where the client address is read.** From the forwarding header only when the request arrives from a proxy declared as trusted in the configuration; otherwise from the connection itself. Without this, an attacker writes any address in the request and never reaches a limit.
7. **A bounded number of keys.** An attacker who submits a new email address at each attempt would otherwise create new rows without end. The address counter is checked first; once it is over its limit, the attempt is refused and no account or pair row is written. One address thus creates at most a fixed number of rows per window (twice its limit, plus its own). An attack from very many addresses is bounded only by their number: this is the limit of a limiter inside the application, and the reason for the host's protection.
8. **The answer.** Status `429` with `Retry-After`, in the format of ADR-0083 with its own public code. The delay says when to try again; it does not promise that the next attempt is accepted. On endpoints that must not reveal whether an account exists (password reset, verification resend), a limit on the account identifier gives the usual neutral answer and sends nothing; only the limit per address answers `429`.
9. **When the limiter is unavailable.** The statement has a short timeout, on the statement and on the wait for a lock, so that waiting connections do not pile up. If it fails or times out on an authentication endpoint, the request is refused with `503`, not `429` since no excess was established; nothing is hashed, and the failure is reported (ADR-0050): an attacker must not be able to remove the limit by slowing the store. With the counters in PostgreSQL this costs little availability, since sign-in needs the same database. Each limit declares this behavior; a limit that protects nothing sensitive (repeated "not found" answers) may let the request pass and log. A project that moves the counters to another store keeps the refusal on authentication endpoints.
10. **Locking someone out.** A limit per account lets an attacker block a victim by failing on purpose. The limit on the pair is the strict one, the limit per account alone is looser, windows are short, and password reset stays available, under its own limits. The numbers are configuration, with documented default values and a consistency check at start-up: a value too strict blocks real people, and a value too loose removes the protection, so both directions are checked.
11. **Mechanism in the package, policies with their owner.** The package holds the mechanism and the limits of authentication. The limits for invitations (C11) and repeated "not found" answers (ADR-0054) are declared by the application, which uses the same mechanism.
12. **Retention and watching.** Rows of ended windows are purged daily, in batches, through an index on the end of the window (ADR-0079). A daily purge does not bound what one day of attack creates (rule 7 does), so the size of the table, the limiter's latency and its lock waits are measured (ADR-0050).

**Proof.**

- Many simultaneous attempts on one key, through several connections, never pass more than the limit, apart from the documented boundary effect; two processes share the count.
- A failed sign-in is counted although its transaction is canceled (`real_commit`); the count survives a `429` answer.
- A refused attempt does not call the hash function.
- A forged forwarding header from an untrusted source does not change the key.
- With the store failing, sign-in answers `503` and does not hash.
- Attempts from one address with a different email each time create a bounded number of rows.
- The known and unknown account receive the same answer under a limit.

**Depends on:** ADR-0009, ADR-0011, ADR-0019, ADR-0046, ADR-0047, ADR-0069, ADR-0072, ADR-0079, ADR-0083.
