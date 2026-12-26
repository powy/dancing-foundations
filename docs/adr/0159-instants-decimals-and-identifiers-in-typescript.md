# ADR-0159: Instants, dates, decimals and identifiers in the Nest.js backend: `Temporal`, strings for decimals, never `Date` or `number`

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decisions NEST-D13, NEST-D17. Implements ADR-0063 (dates, time zones, numbers) and ADR-0084 (identifiers) in TypeScript. Priority P2: a clear recommendation, but the trap is silent, so it gets a record

**What is decided.** ADR-0063 fixes the wire formats: instants in UTC with exactly six fractional digits, dates without time, decimals and large integers as strings. JavaScript's defaults break three of them without any error: `Date` holds milliseconds, so the last three digits of every instant read from PostgreSQL are lost; `JSON.parse` reads every number as a double; and `pg` returns `timestamptz` as a `Date` and `numeric` as a string, `date` as a `Date` at local midnight. This record decides the types the backend uses instead.

| Option | Pros | Cons |
| --- | --- | --- |
| **`Temporal.Instant` and `Temporal.PlainDate` in code; decimals as strings, computed with a decimal library only where a feature computes; one set of type parsers and serializers in `core/` (chosen)** | `Temporal` is part of the language and on by default in Node.js 26 (ADR-0152), with no dependency; nanosecond precision, so PostgreSQL's microseconds survive a round trip and a value sent back equals the stored one; an instant and a date are different types, so "a date stored as midnight UTC" (ADR-0063, point 2) cannot be written by accident; comparison and arithmetic are exact | Newer than `Date`: fewer examples, and libraries that expect a `Date` need a conversion at their boundary; requires Node.js 26 |
| Instants as ISO strings everywhere (the driver returns text, the code never parses) | Nothing can be lost; the simplest | Comparing and adding durations on strings is error-prone; expiry rules (sessions, links) need real arithmetic |
| JavaScript `Date` | What every library and example uses | Milliseconds only: the API would round what the database stores, two rows created in the same millisecond show the same instant, and a cursor built from a rounded value skips or repeats rows (ADR-0060) |
| A date library (Luxon, date-fns, Day.js) | Familiar | Built on `Date`, so the same precision; the base bans date libraries on the frontend for `Intl` (ADR-0047) |

**Justification.** The contract's precision is the database's, chosen so that nothing is rounded (ADR-0063). Only two representations keep it in JavaScript: text, or `Temporal`. `Temporal` is the one that also makes expiry and window arithmetic safe, and Node.js 26 made it free.

**Rules.**

1. **In `core/`, once:** `pg` type parsers for `timestamptz` (to `Temporal.Instant`), `date` (to `Temporal.PlainDate`), `numeric` and `int8` (kept as strings); the matching Drizzle column types (ADR-0153); the zod field types of ADR-0155; and one serializer that writes an instant as UTC with `Z` and exactly six digits. No response formats an instant by other means, and a test reads the format with the database session set to another time zone (a proof of NEST-S4).
2. **`Date` is banned** in application code: `new Date`, `Date.now` and `Date.parse` are refused by the linter outside the few adapters that hand a `Date` to a library (cookie expiry, the S3 client), where the conversion is explicit.
3. **The clock.** `utcNow()` in `core/` returns a `Temporal.Instant`; it is called at the edge and passed down (ADR-0047). Rate-limit windows use the database's clock, as in the base (ADR-0085).
4. **Decimals and money** are strings from the database to the response. A feature that computes on them adds a decimal library behind a helper, with a record; the foundation's own code computes none.
5. **Integers beyond 2^53** are strings on the wire and `bigint` in code.
6. **Durations** are integers with the unit in the name (`timeout_seconds`), as the contract says; `Temporal.Duration` stays inside functions.
7. **Identifiers.** One helper in `core/` returns UUIDv7 (and UUIDv4 where a time must not be encoded), from the `uuid` package (version 14, which generates version 7 since its version 10); `crypto.randomUUID()` and other generators are banned outside it. The identifier is generated when the object is built, not by the database (ADR-0084). Node.js has no built-in UUIDv7, unlike Python 3.14: this is the one place where the base uses its standard library and this backend a dependency.
8. **Cursors** (ADR-0060) carry instants in the six-digit text form, so a position is exact. What a cursor, an `ETag`, an idempotency fingerprint or a rate-limit key contains is opaque and private to this backend: only the instants a client can read are contract.

**Parity note.** With these rules the Nest.js backend returns byte-identical instants to the FastAPI backend for the same stored value. Without them it would differ in the last three digits on every timestamp, and the conformance suite's comparison of a written and re-read instant would fail: that test exists for this reason (ADR-0124).

**Discussion.**

- **Before Node.js 26.** A project pinned to Node.js 24 uses a `Temporal` polyfill behind the same `core/` types; nothing else changes.
- **JSON.** `Temporal` types serialize through the response schemas of ADR-0155, never through `JSON.stringify`'s defaults; a test fails if a `Temporal` value or a `bigint` reaches the default serializer.

**Depends on:** ADR-0047, ADR-0060, ADR-0063, ADR-0084, ADR-0085, ADR-0124, ADR-0152, ADR-0153, ADR-0155.

## Sources

- [Node.js 26.0.0 release notes (Temporal enabled by default)](https://nodejs.org/en/blog/release/v26.0.0)
- [TC39, Temporal proposal documentation](https://tc39.es/proposal-temporal/docs/)
- [node-postgres, data types and type parsers](https://node-postgres.com/features/types)
- [PostgreSQL, date/time types (microsecond resolution)](https://www.postgresql.org/docs/current/datatype-datetime.html)
- [uuid changelog (version 7 support)](https://github.com/uuidjs/uuid/blob/main/CHANGELOG.md)
- [RFC 3339](https://www.rfc-editor.org/rfc/rfc3339)

## Consolidation notes

- The reference to ADR-0160 now points to the shared conformance record ADR-0124 (R20).
- Rule 8 states that opaque values are private to a backend (R24). The ruling confirms the rest of this record as written: six fractional digits, `Date` banned, `Temporal`.
- The decision itself is unchanged.
