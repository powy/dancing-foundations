# feat(auth): check authenticator codes and recovery codes for the operators' second factor

- **Task ID:** 2026-12-24-0212Z_none_operator-second-factor-functions
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: authenticator codes and recovery codes as pure functions of the authentication package)
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 82 on feat/operator-second-factor-functions, base main
- **Feature flag:** none

## Context
An operator of the backoffice proves a second factor at every sign-in (BKO-R3, ADR-0116). This adds the functions that decide it to the authentication package, in `foundation_auth.second_factor`: checking an authenticator code at an instant, encrypting and reading its secret, making ten recovery codes and using one. A code outside its window, or used before, is refused. The functions know no table: they return what the application stores so that a code works once.

The stored formats that ADR-0116 leaves to the contract are written to the byte in `contract/stored-formats.md` (BKO-D41), with vectors in `contract/auth-vectors.json` and the cases CASE-OPS-001 to CASE-OPS-003, so that an operator enrolled under one backend can sign in under another. The package gains pyotp, the library ADR-0116 names, and declares cryptography, which was already installed through authlib and joserfc.

Nothing calls these functions yet: the operator tables, the routes, the settings and the attempt limits of BKO-S1 are not part of this change.

## Decisions made during the work
- To confirm: the stored formats (BKO-D41). They cost nothing to change until an operator is enrolled; afterwards a change means encrypting the secrets again and giving new recovery codes.
  - An authenticator code is TOTP with HMAC-SHA-1, six digits, 30 seconds and a 20-byte secret. Alternative: SHA-256 or eight digits, which some authenticator applications ignore.
  - The secret is encrypted with AES-256-GCM, bound to the factor's identifier. Alternative: no binding, and a value copied to another operator's row would be read.
  - The key identifier is computed from the key (8 bytes of its SHA-256). Alternative: a name chosen in the settings, which can be configured wrong.
  - A recovery code is 24 base32 characters (120 bits) stored as a plain SHA-256. Alternative: a shorter code under Argon2id, easier to type, with up to ten slow hashes for one check. OWASP ASVS 5.0 (6.5.2) accepts a plain hash from 112 bits.
- To confirm: `cryptography` is declared as a direct dependency, named in BKO-D41 and in no decision record. Alternative: the encrypted JSON format of joserfc, a longer text value.
- To confirm: the glossary receives *second factor*, *authenticator code* and *recovery code* now, although the spec applies its terms when it is approved: `AGENTS.md` asks for a concept's name before its code. The other terms of the spec are left for the changes that use them.
- To confirm: the spec is still a draft and ADR-0116 still Proposed; the slice follows them as written and changes neither status.
- The random values (secret, codes, nonce) are made inside the functions, as `tokens.py` does. A nonce given as an argument could be used twice with one key, which breaks AES-GCM.
- `use_recovery_code` returns the hashes that remain, not the one it matched. The operator tables may prefer one row per code: `hash_recovery_code` is public for that.

## Findings
- Two steps next to each other can share a code (steps 37079356 and 37079357 of the RFC 6238 secret do). Accepting the earlier one would leave the code usable a second time, so the latest matching step is the one accepted; two vectors hold the case.
- Python's base32 decoder accepts `=` padding, so a text of 24 characters could decode to fewer than 15 bytes; the length of the result is checked, with a vector.

## Open points
- Single use under two simultaneous requests depends on the caller holding a lock on the row from the read to the write. The change that adds the tables and the sign-in has to prove it with two transactions.

## How to check
- `uv run --locked --directory packages/auth pytest tests/test_second_factor.py`: the vectors, the window, the single use, the refusals.
- `mise run test:consumer`: the functions from the installed wheel.
- `mise run lint`, `mise run typecheck`, `mise run test`.

## Verification
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: services,compatibility,image,e2e (the smoke test ran)". It ran lint, types, the unit, frontend (175) and backend tests (1346), the schema, the dependency and image scans, conformance and the smoke test.
- `mise run test:consumer`: 12 passed. The package's tests: 251 passed.
- The vectors were computed with Node's `crypto`, not with the code they test; the first six codes are RFC 6238's.
- Red tests first. The arbiter asked for the vectors of a code shared by two steps and for BKO-D41 before approving; both were added, then 53 of 54 tests failed on the unwritten functions (the last one tests a declaration).
- Each of these faults, planted in the module, makes tests fail: a window of two steps, the last accepted step ignored, the earliest matching step taken, the form of a code not checked, the factor not bound, the key identifier ignored, a used recovery code kept, the hash of the text in place of its bytes, padding accepted.
- Review: no blocking finding from the behavior, quality and security reviews. General review: done, findings in .agent-review/round-1/general-review.md (one P2, two P3). The arbiter accepted these as minor, and they are fixed: lengths enforced at encryption and at reading, an instant without an offset refused, the consumer test, the locking said in the module, the error documented, the key's name, `cryptography` named in BKO-D41, the BKO-R3 markers removed from tests that open no session. It rejected returning the matched hash in place of the remaining ones: a lock on the row is allowed by ADR-0069.
- Size: about 670 changed lines without the lockfiles, of which about 415 are tests and vectors.
