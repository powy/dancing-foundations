# ADR-0179: Error policy in Rust: `Err` is always a failure, business outcomes are an enum in `Ok`; problem details from the shared code registry

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Repository and project structure
- **Related:** spec decisions RUST-D9, RUST-D11 and RUST-D12 (P2; given a record because the convention touches every function). The Rust counterpart of ADR-0091 (error policy) and ADR-0083 (error format)

**What is decided.** ADR-0091 separates two kinds of error: a **business outcome** a caller handles on purpose is returned as a typed value; a **failure** (bug, outage, timeout) is raised and handled once at the edge. Rust has no exceptions: everything is returned, in `Result<T, E>`, and the `?` operator passes an `Err` up to the caller. This record decides how the two kinds are told apart in Rust, and how the edge turns them into the problem details of ADR-0083.

| Option | Pros | Cons |
| --- | --- | --- |
| **`Result<Outcome, Failure>`: `Err` is only ever a failure; `Ok` holds an enum that names the success and each business outcome (chosen)** | One rule a reader can hold: `?` propagates failures and nothing else, exactly what "raised" means in the base; a business outcome cannot travel upward unseen; the enum is the union type of ADR-0091, and `match` on it is exhaustive by the language, with no `assert_never` to remember | Not the most common Rust shape: many codebases put business errors in `Err`; success is one variant among others, so the happy path needs a `match` instead of `?` |
| The common Rust shape: `Result<T, DomainError>`, with business outcomes as variants of an error enum and one `Internal` variant for failures | Idiomatic; `?` everywhere; libraries such as `thiserror` are built for it | `?` silently passes a business outcome to the caller's caller, which is the "hidden" path ADR-0091 exists to remove; every `match` on the error must also carry the `Internal` arm; the two kinds share one type |
| Nested results: `Result<Result<T, Refused>, Failure>` | Success and refusal are separated, failure too; `?` on the outer layer only | Harder to read in signatures; invites a `From` conversion that flattens the two layers back |
| Panics for failures (`unwrap`, `expect`) | Closest to "raise" | A panic is for a bug, not for a database outage; it unwinds a task and loses the error's context; banned by lint (ADR-0181) |

**Justification.** The base chose its policy so that "nothing is hidden: the type checker makes every caller handle every outcome, while bugs and outages keep one central path". In Rust the central path is `?`, so the rule that keeps it central is that only failures may travel on it. The first option states that as a property of the type.

## Rules

1. **Which kind:** ADR-0091's test question, unchanged.
2. **Shape.** Each operation with business outcomes has an enum named after it, whose variants are named after what happened and carry what the caller needs:

   ```rust
   pub enum RefundOutcome {
       Refunded(Refund),
       ExceedsPayment { max_amount_cents: i64 },
       OrderNotRefundable,
   }

   pub async fn refund_order(/* … */) -> Result<RefundOutcome, Failure> { /* … */ }

   // In the handler: every outcome handled, checked by the compiler
   match refund_order(&mut uow, context, order_id, amount_cents).await? {
       RefundOutcome::Refunded(refund) => Ok(Json(RefundResponse::from(refund)).into_response()),
       RefundOutcome::ExceedsPayment { max_amount_cents } => {
           Ok(problem(Code::RefundExceedsPayment { max_amount_cents }))
       }
       RefundOutcome::OrderNotRefundable => Ok(problem(Code::OrderNotRefundable)),
   }
   ```

   A pure rule returns its own small enum (`RefundDecision`); a yes-or-no rule returns `bool`. An operation with no business outcome returns `Result<T, Failure>`.
3. **No wildcard arm on an outcome enum.** `_ =>` would let a new outcome pass unhandled. Clippy's `wildcard_enum_match_arm` is denied in the workspace, so adding a variant breaks the build at every caller, which is ADR-0091's `assert_never`.
4. **`Failure` is one type,** defined in `core`: an opaque error with its chain of causes and a backtrace, built on `anyhow` (1.0.105). Any library error converts into it with `?`. Adapters keep typed errors where code acts on the category: the *transient*, *permanent* and *refused* of ADR-0065 are a `thiserror` (2.0.21) enum, because the retry code matches on it; a provider's business answer is an outcome.
5. **Decide, then write** (ADR-0091 rule 3): unchanged, and still checked by review. A returned outcome ends the unit-of-work block by a rollback when the service says so, and the block's closure returns the outcome; a `Failure` always rolls back (ADR-0172).
6. **Database constraints.** A constraint violation arrives as a database error carrying the constraint's name. One function in `core` translates the known names to `409` with their public code (ADR-0069); an unknown one stays a failure.
7. **Checks before the handler raise.** Session, CSRF, organization membership, permission and feature flag are Axum extractors or layers; each returns a rejection type that becomes its problem response through one central mapping. This is ADR-0091's "dependencies raise".
8. **Panics are bugs.** `unwrap`, `expect` and `panic!` are denied outside tests. A panic that still happens is caught by a layer (`tower-http`'s catch-panic), logged with its backtrace and answered as a generic `500`; the process keeps serving. In a job it counts as a failed attempt. The release profile keeps unwinding (`panic = "unwind"`), which that layer needs.
9. **Tasks.** A returned outcome ends the job as succeeded, logged; an `Err(Failure)` goes to the retry policy; a failure marked permanent fails at once (ADR-0052).
10. **Catching.** An `Err` is matched only to recover, to translate, or to add context (`.context("…")`); a discarded `Result` is a compiler warning, and warnings are errors in CI.

## Problem details (ADR-0083)

- **One registry, generated.** The public codes, their status, problem type and parameter schema come from the shared file `contract/problem-codes.json` (ADR-0120). A build script turns it into a Rust enum, `Code`, with one variant per code and typed fields for its parameters. A response can therefore only contain a registered code with its declared parameters: the allow-list of ADR-0083 is the type.
- **A small type of our own** for the envelope (`type`, `title`, `status`, `code`, `params`, `errors`, `request_id`), serialized with `application/problem+json`. The `problem_details` crate (0.11.0) does the same; it is not used because the envelope is thirty lines and the constructor must accept only a `Code`.
- **Every default answer of Axum is replaced.** Axum answers a malformed body, a bad path parameter or an unknown route with plain text. The application uses its own extractors (`ApiJson`, `ApiPath`, `ApiQuery`) and fallback handlers, so every response under `/api` is a problem document: unknown route `404`, wrong method `405` with `Allow`, unsupported content type, malformed JSON `400`, unknown query parameter, body too large `413`, each with its code from the registry. Headers that carry meaning are kept (`WWW-Authenticate`, `Retry-After`, `Allow`). A test walks the router and asserts it.
- **Failures** become a generic `500` with `request_id`. The logs and the request's span get the type of the error and the place where it became a `Failure`, never its text or its causes, which may quote a submitted value (ADR-0050, `contract/settings.md`; corrected on 2026-12-25, RUST-D63).

## Validation (ADR-0047's "shape of data")

| Option | Pros | Cons |
| --- | --- | --- |
| **`serde` for the shape, `validator` (0.21.0) for the constraints, an explicit mapping to public codes (chosen)** | Each `validator` error is a code and named parameters (`length`, `min`, `max`), which map directly to ADR-0083's code and allowed parameters; the most used validation crate; released in 2026 | Field rules are attributes that can be forgotten on a new field; the submitted value is among the error's parameters and must never be copied, so the mapping copies only what the registry allows |
| `garde` (0.23.0) | Every field must state a rule or an explicit skip, so a forgotten field does not compile | Its errors carry a message, not a code with parameters (to confirm), so the mapping to public codes would parse text; a smaller user base |
| Validate the raw JSON against the operation's schema from the contract document, then deserialize | Lists every error of a malformed body, as Pydantic does; the codes follow the schema's keywords, the same in every language | Every request is parsed twice; the document becomes a run-time dependency; unusual in Rust; not needed since the contract asks for at least one shape error only |

- **Parse, don't validate.** A request type that deserialized and validated is the typed object services accept; values with an invariant (an email address, a non-empty title) are newtypes with one constructor.
- **Unknown members and parameters are refused** (`deny_unknown_fields`), as ADR-0061 requires for query parameters.
- **How many errors a `422` lists (RUST-D12).** The contract states it (`contract/behavior-cases.md`): a body with a **shape error** (wrong JSON type, missing required field, unknown field, malformed JSON) answers `422`, or `400` for malformed JSON, with **at least one** entry in `errors`, and clients must not rely on the list being complete; a well-shaped body that breaks **constraints** (length, range, format) lists **all** violated constraints, and `errors` is compared as a set. This is exactly what the chosen option gives: `serde` stops at the first shape error, located by `serde_path_to_error`; `validator` then reports every constraint error. So the Rust backend **conforms to the contract; it is not a documented difference.** FastAPI keeps listing every shape error; the contract only promises less. The conformance suite sends one shape fault at a time.
- **Codes are defined by constraint** (`string_too_long` for a `maxLength`), not by a validator's error type; the mapping from `validator`'s codes and from serde's error kinds to the registry is one explicit table in `core`. The `location` path has the contract's form (the source, then the field path: `["body", "title"]`).
- If the owner wants the contract to promise the full list for shape errors too, the third option above is the way, for the price stated, and the Nest.js backend pays the same.

## Partial updates (ADR-0062)

- A flat patch type declares each field as `Option<Option<T>>` with `serde_with`'s `double_option` (3.25.0): outer `None` is absent, `Some(None)` is `null`, `Some(Some(v))` is a value. `null` on a required field is refused by a validator, not by the type, as ADR-0062 says.
- A nested document (account settings, ADR-0016) is merged on the raw JSON with `json-patch`'s `merge` (5.0.0), which implements RFC 7396, and the whole result is then deserialized and validated: the four steps of ADR-0062's utility.

**Depends on:** ADR-0047, ADR-0052, ADR-0061, ADR-0062, ADR-0065, ADR-0069, ADR-0083, ADR-0091, ADR-0120, ADR-0172, ADR-0174, ADR-0181.

## Sources

- [The Rust Book, recoverable errors with `Result`](https://doc.rust-lang.org/book/ch09-02-recoverable-errors-with-result.html)
- [thiserror](https://crates.io/crates/thiserror) (2.0.21) and [anyhow](https://crates.io/crates/anyhow) (1.0.105)
- [Clippy, `wildcard_enum_match_arm`](https://rust-lang.github.io/rust-clippy/master/index.html#wildcard_enum_match_arm)
- [Wlaschin, Against Railway-Oriented Programming](https://fsharpforfunandprofit.com/posts/against-railway-oriented-programming/)
- [RFC 9457, Problem Details for HTTP APIs](https://www.rfc-editor.org/rfc/rfc9457)
- [problem_details](https://crates.io/crates/problem_details) (0.11.0)
- [validator](https://crates.io/crates/validator) (0.21.0) and [garde](https://crates.io/crates/garde) (0.23.0)
- [serde_with, `double_option`](https://docs.rs/serde_with/latest/serde_with/rust/double_option/index.html)
- [json-patch, `merge` (RFC 7396)](https://docs.rs/json-patch/latest/json_patch/)
- [axum, error handling and rejections](https://docs.rs/axum/latest/axum/extract/index.html#customizing-extractor-rejections)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R8:** the paragraph on how many errors a `422` lists no longer recommends "a documented difference". The contract itself now says "at least one" for shape errors and "all" for constraint violations, so the Rust backend conforms. Codes for malformed JSON, unsupported media type and unknown query parameter come from the registry.
- **R20:** `contract/problem-codes.json` is defined by ADR-0120 (it was attributed to ADR-0174).
- **R11:** rule 9 (tasks) is unchanged; the job statuses seen outside the engine are in ADR-0177.
