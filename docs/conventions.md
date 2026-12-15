# Coding Guidelines

This project's additions are in [In this project](#in-this-project), at the end. Where they conflict with the guide, the guide wins.

Guidelines and design standards for AI agents and human contributors. They are defaults, not dogma: you may depart from a rule when it makes the code more readable, as long as you explain why in the pull request. Rule 1 (security) is the exception: it is never skipped.

The principles are language-neutral. Follow the conventions and idioms of the language and framework you are working in (casing, collection types, iteration style); examples below are in Python for illustration only.

In this guide, a **boundary** is an entry point that receives outside input and drives I/O: request handlers, jobs, queue workers, CLI commands. The code a boundary calls to reach the outside world (repositories, API clients) is I/O code, not decision logic.

## Overview

| Rule | Key principle |
|---|---|
| 1. Security | Validate untrusted input and its size, check permissions where you act, no secrets in code or logs |
| 2. Typed boundaries | Parse external data into typed objects once, at the boundary |
| 3. Explicit naming | Names reveal content and meaning, include units, no single-letter names |
| 4. Readable flow | One purpose at one level of abstraction per function |
| 5. Pure decisions | Pure logic at the core, side effects pushed to the boundaries |
| 6. Visible mutation | Don't change received data unless the name says so; no global mutable state |
| 7. Structure for a current need | No inheritance, abstraction, speculative code, dependency or optimization without a present need |
| 8. Error handling | Handle each error explicitly, once; never hide it |

## Scope

- **New code in a project that follows this guide:** apply all the rules below.
- **Existing code with its own style:** match the surrounding style. Apply a rule only where it does not conflict with the existing code.
- **Rule 1 (security) applies everywhere,** whatever the existing style.
- **Do not restyle code you are not changing.** A style refactoring is a dedicated PR, done only on request, and changes no behavior.

## Detailed rules

When two rules conflict, the one listed first wins.

### 1. Security is never traded away

- Validate untrusted input before using it, including its size: enforce limits at the boundary, or process it in a way that doesn't depend on its size (streaming, no recursion whose depth follows the input, no loading everything into memory at once).
- Permissions, quotas and state can change, so check them when the operation runs. Where possible, make the check part of the action (a conditional update, a constraint, a transaction) so nothing can change between the two.
- Secrets and personal data never appear in code, logs or error messages.

### 2. Parse external data into types at the boundary

- Parse external data once, at the boundary, into typed objects. External includes requests, queue messages, webhooks, third-party API responses, LLM and agent outputs, files, configuration and environment, and stored data written by earlier code.
- Internal code takes typed objects, not raw maps, for any data it reads or makes decisions on. Data it only stores or forwards can stay opaque.

### 3. Names say what things are

- Name variables after what they hold: `refund_amount_cents`, `eligible_orders`. Not `data`, `result`, `tmp` or `users2`. Don't encode the type (`user_list`, `str_name`).
- Include units and exact meaning in the name when they are not obvious.
- Functions that act are verbs. Functions that write, charge, send or delete name the effect so it is obvious at the call site: `send_invoice`, `delete_account`.
- Functions that compute are named for what they return (`total_price`) or read as questions (`is_expired`, `can_cancel_order`).
- Name booleans positively: `is_enabled`, not `is_not_disabled`.
- No single-letter names, including loop indexes: every name must be searchable and still clear when the code gets messy. Use the language's placeholder (such as `_`) for an ignored value.
- Names make sense at the business level and are unambiguous. Use the business's terms when they are precise; when a term means several things, even inside the business, qualify it or pick a precise name.
- One concept, one name: do not use synonyms across the codebase.

### 4. A function reads like the operation it performs

- Each function has one purpose at one level of abstraction. An order process reads as its steps, in order: reserve items, charge, confirm.
- When effects must happen in a specific order, keep that order visible in one place.
- Extract a helper when its name lets the reader follow the calling code without opening it. If the reader has to open it anyway, keep the code inline. Readability decides where to split, not line count.
- Avoid splitting so finely that following one operation means jumping across several files.
- Handle edge cases first and return early; keep the main path unnested.
- No boolean parameters that switch behavior: write two functions, or pass a named option.
- Comments say what the code can't: why, constraints, decisions. If a comment explains what the code does, rename or extract instead.

### 5. Decisions are pure; effects stay at the boundaries

- Business rules and calculations take the inputs they need and return a value: no database, no network, no hidden state. Anything that can differ between calls is passed in as an argument: the current time, random values, settings that vary by environment. Fixed values can stay as named constants (`MAX_RETRIES`).
- Boundaries do the I/O, directly or through I/O code (repositories, API clients), and call the pure functions.
- When the logic is a state transition (a game turn, a workflow step), write it as `(state, event) -> new_state`.
- UI: components render from their inputs and state. Derived values are computed, not stored. Side effects (fetching, subscriptions, timers) go in the framework's dedicated mechanism, not in the rendering code.
- Purity is about boundaries, not programming style: loops, local variables and classes are fine inside a pure function.

### 6. Mutation is local or visible

- Don't change data you received unless that is the function's stated purpose. If it is, the name says so and the function returns nothing. Otherwise return a new value; use immutable types where the language makes it practical. Resources whose job is to perform effects (database sessions, connections, clients) are not data: using them is fine.
- For large or performance-critical data (arrays, buffers, per-frame game state), in-place updates are fine under the same rule.
- No module-level or global variable that code changes at runtime. Shared resources (connection pools, caches) are created at startup and passed in.
- Mutating local variables inside a function is fine; what matters is what the caller can observe.

### 7. Add structure only for a current need

- Inherit only from classes designed for it (framework base classes, your own error hierarchy). Otherwise, compose.
- Add an interface or generic layer only when a second real use case exists, or when it makes possible a test that couldn't be written otherwise.
- Build for the current need: no parameters, options or extension points for hypothetical future use. Remove code that is no longer used instead of keeping it "just in case." Feature-flagged code is temporary on purpose: mark it with a comment saying to remove it once the feature is validated in production.
- Add a dependency only when it saves real work; for small needs, prefer the standard library.
- Write the clearest version first; optimize only for a problem you have measured.

### 8. Handle errors once, explicitly

- Follow the project's error policy. If there is none:
  - Expected failures (not found, conflict, insufficient funds) are part of the function's contract. Give each one a specific, named error the caller can branch on. Don't use a generic error, a message string the caller has to parse, or a null or sentinel value like `-1` that could be mistaken for a real result.
  - Unexpected failures (bugs, broken invariants) are not handled locally. Let them propagate to the boundary.
- Intercept an error only to recover from it, translate it, or add context. Either handle an error or pass it on, not both: don't log an error and then pass it on.
- Boundaries turn errors into a response, retry or alert, and log them once with context.
- Retry only transient failures (timeouts, unavailable services, rate limits), only for operations that are safe to repeat, and within a bounded total.
- Never hide an error: no empty handler, no silent fallback to a default value. A catch-all belongs only at the outermost boundary.

## Examples

### Recommended

The decision is pure and the effect happens at the boundary:

```python
def is_token_expired(issued_at: datetime, lifetime: timedelta, now: datetime) -> bool:
    return now - issued_at > lifetime


async def revoke_expired_token(token: Token, session: AsyncSession, now: datetime) -> None:
    if is_token_expired(token.issued_at, TOKEN_LIFETIME, now):
        await mark_token_revoked(session, token.id)
```

### Avoid

A "check" function that writes, uses cryptic names, reads the clock directly and mutates its argument:

```python
async def check(t, s):
    t.expired = datetime.now() - t.issued_at > LIFETIME
    await s.commit()
```

## In this project

What this project adds where the guide says nothing, or how a rule applies to this stack.

- **Boundary side (rule 5).** Services do I/O too: they load, call the pure rules and write. They belong with the boundaries, not with the decision logic ([ADR-0047](adr/0047-code-style.md)). External services are reached through their adapter ([ADR-0065](adr/0065-calling-external-services.md)).
- **Immutable data between layers (rule 6).** Frozen Pydantic models or `@dataclass(frozen=True)`, nested values included: a frozen model holding a `list` or `dict` can still be changed, so use `tuple`, `frozenset` or a read-only mapping where a rule relies on it ([ADR-0047](adr/0047-code-style.md)).
- **Error policy (rule 8).** A business outcome a caller handles on purpose is returned, as a frozen dataclass in a union return type (`Refund | RefundExceedsPayment`), handled with `match` and `assert_never`. A bug, outage or timeout is raised and handled once at the edge. A service takes its decisions before its first write. Route dependencies and frontend data fetching raise ([ADR-0091](adr/0091-error-policy.md)).
- **No functional-programming libraries**, monads, point-free style or Result libraries ([ADR-0047](adr/0047-code-style.md)).
- **One way to do common things.** HTTP through the service's adapter, identifiers from the UUIDv7 helper, the time from `utc_now()` passed down as an argument, configuration from the settings object, logs through `logging`. The linters reject the alternatives ([ADR-0047](adr/0047-code-style.md)).
- **Duplicated code.** Merge similar code when the copies change together for the same reason, not because they look alike. A shared function that grows parameters and conditions to serve its callers is copied back into them ([ADR-0047](adr/0047-code-style.md)).
- **Comments.** A decision is cited by its ID (`# ADR-0044: …`). A `TODO` cites a ticket. The `api.py` of each platform module and the authentication package's public modules document their contract.
- **Names** come from the [glossary](glossary.md); add a new concept there first ([ADR-0090](adr/0090-vocabulary.md)).
- **Feature flags** are marked `FLAG-CLEANUP(<name>): <what to remove>` ([ADR-0089](adr/0089-feature-flags.md)).
- **Names of constraints and indexes** follow one convention, set in the metadata (`NAMING_CONVENTION` in `backend/src/app/core/database.py`), so no tool invents one and every backend writes the same names; an error is translated into its public code by the constraint's name ([ADR-0121](adr/0121-database-schema-and-migrations-with-several-backends.md) rule 4). A name is built from the table and **all** the columns it covers, joined by `_`, so two rules on one table never collide: primary key `pk_<table>`; unique `uq_<table>_<columns>`; foreign key `fk_<table>_<columns>_<referred table>`; index `ix_<table>_<columns>`; unique index that is not a constraint `uq_<table>_<columns>`; check `ck_<table>_<what it requires>` (the end is chosen by hand: `ck_email_outbox_status_known`). An index on an expression or with a condition starts with `ix_<table>_` (`uq_<table>_` when unique) and says what it covers. A name stays within PostgreSQL's 63 characters: a longer one is shortened, so it is refused, not cut. A migration writes the name out (`op.f("pk_items")`); a test fails on any name of the migrated database that does not follow the convention.
