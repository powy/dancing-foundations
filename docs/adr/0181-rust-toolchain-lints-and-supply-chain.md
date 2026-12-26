# ADR-0181: Rust toolchain, lints, dependency checks, build and image

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Tooling, CI/CD and license
- **Related:** spec decisions RUST-D20 to RUST-D25 (all P2 or P3; grouped in one record for room). The Rust counterpart of ADR-0012, ADR-0013, ADR-0014, ADR-0038, ADR-0078, ADR-0094 and ADR-0100

**What is decided.** The everyday tooling of the Rust backend. Most of it has one obvious answer in Rust, because the language ships its own package manager, formatter and linter; the real choices are the lint level, the dependency checks, the caching and the image. Versions were read on 2026-12-14.

## 1. Toolchain and dependencies (ADR-0012)

- **Cargo** is the package manager; `Cargo.lock` is committed. There is no alternative to compare.
- **The toolchain is pinned exactly** in `backend-rust/rust-toolchain.toml` (today `1.100.1`, edition 2024, with `rustfmt` and `clippy`). rustup reads that file by itself, and so does Renovate (manager `rust-toolchain`). mise installs rustup and the Cargo tools at exact versions (ADR-0035); it is told to read the toolchain file (`idiomatic_version_file_enable_tools`), and `mise.toml` holds no second Rust version, since a `rust` entry there overrides the file.
- **Version policy.** The backend is an application, not a library: it follows the latest stable release, proposed by Renovate every six weeks after its waiting period. `rust-version` in the manifests equals the pinned toolchain. The `auth` crate, which other projects install, states the same value at each of its releases; raising it is a minor version.
- **No nightly.** Nothing in the backend needs an unstable feature; `async fn` in traits (1.75) and async closures (1.85) are stable.

## 2. Format and lint (ADR-0013, ADR-0014)

- **rustfmt**, default style, checked by `cargo fmt --check`. **The compiler** is the type checker: ADR-0014 has no counterpart to choose.
- **Clippy**, with warnings as errors in CI (`-D warnings`). The level is the choice:

| Option | Pros | Cons |
| --- | --- | --- |
| **Default groups, plus `pedantic` with a short written allow-list, plus restriction lints chosen one by one (chosen)** | Catches what matters for this codebase (see the list); every exception is a line with a reason in the workspace manifest | A list to maintain; `pedantic` gains lints at each release, so an upgrade can bring new findings |
| Default groups only | No noise | Lets through `unwrap()` in handlers, lossy casts and locks held across `await`, which are the usual production bugs |
| Everything, `restriction` included | Maximal | Clippy's own documentation says not to enable `restriction` as a whole: its lints contradict each other |

  Lints are declared once in `[workspace.lints]` and inherited by every crate. The restriction lints kept: `unwrap_used`, `expect_used`, `panic`, `todo`, `unimplemented` (all allowed in tests), `dbg_macro`, `print_stdout`, `print_stderr`, `await_holding_lock`, `disallowed_methods`, `disallowed_types`, `disallowed_macros`, and the compiler lints `unsafe_code = "forbid"`, `unreachable_pub`, `missing_docs` on the interface crates (ADR-0178). They are the counterpart of the Ruff rules of the base: `E722`/`BLE001`/`S110` become "no `unwrap` and no swallowed `Result`" (an unused `Result` is already a compiler warning), `TID251` becomes `disallowed_methods`, `T20` becomes `print_stdout`, `DTZ` disappears because the date type always carries its offset.
- **`TODO` cites a ticket** (`TD003`): no Clippy lint does this; the repository's own check script (the one that checks `FLAG-CLEANUP` comments) gains the rule for `.rs` files.
- **Unused dependencies:** Cargo reports them itself since 1.100; no extra tool.

## 3. `unsafe` policy

`unsafe_code = "forbid"` in every crate of the workspace: the project writes none. The `unsafe` code inside dependencies is not audited by the foundation; what is checked is their origin, license and advisories (below). cargo-vet (0.10.5), which records a human audit per dependency version, was considered and not adopted: its cost is real at every update and no reviewer exists for it; a project with that requirement adds it.

## 4. Dependency checks (ADR-0078, ADR-0094)

| Check | Tool | Why this one |
| --- | --- | --- |
| Known vulnerabilities | **OSV-Scanner on `Cargo.lock`**, the tool already used for `uv.lock` and `pnpm-lock.yaml` | One tool, one exception file format and one nightly scan for every lockfile; RustSec advisories are in the OSV database |
| Licenses; forbidden and duplicate crates; crate origin; unmaintained, unsound and yanked crates | **cargo-deny** (0.22.3) | It reads each crate's own SPDX expression (`MIT OR Apache-2.0` is the Rust norm, and an expression needs evaluating); `bans` enforces rustls-only and no second copy of a core crate; `sources` accepts crates.io only; its advisory check is limited to the informational kinds OSV-Scanner does not gate on |
| The image | Trivy, with the binary built by `cargo auditable` (0.7.8) so the scanner sees the exact crates inside it | Same tool as the base |
| Code analysis on a public repository | CodeQL, which supports Rust (generally available since October 2025, read from the changelog's title only) | Same rule as ADR-0095 |

- cargo-audit (0.23.0) is not added: it reads the same RustSec database as cargo-deny and OSV-Scanner.
- **One list of licenses.** `deny.toml`'s list must equal ADR-0094's; a check of the repository compares the two. A Rust dependency tree commonly needs licenses that list does not have yet: `Unicode-3.0` (Unicode data crates) and `Zlib` are near certain, `CDLA-Permissive-2.0` (root certificates) possible. They are all permissive. They are added to ADR-0094 as a dated amendment by the pull request that brings the first `Cargo.lock`, with what was read; the exact set could not be known before that lockfile exists. Whether adding to the list counts as rewriting an accepted record is a question for the owner; the Nest.js backend does the same for its npm tree. `webauthn-rs` (passkeys of operators, ADR-0116) is MPL-2.0, which ADR-0094 already accepts.
- **Exceptions** are dated, in `deny.toml` (cargo-deny's ignore entries accept a reason; the date goes in the `# expires YYYY-MM-DD: reason` comment line that ADR-0078 defines) and in `osv-scanner.toml`.
- **Renovate:** manager `cargo`, which understands `[workspace.dependencies]` and updates `Cargo.lock`; the OpenTelemetry crates and the `tracing` bridge are one group (ADR-0050), as are `sqlx` and `sqlx-cli`; the job engine and `sqlx` are never merged automatically (ADR-0053's rule). The waiting period of ADR-0078 applies; Cargo 1.100's own `min-publish-age` setting gives the same protection to a developer running `cargo update` by hand.

## 5. Build time and caching

Rust builds are slow, and this is the main daily cost of this backend. What is done about it:

- **Development:** debug builds, incremental; the workspace split (ADR-0178) limits what is rebuilt; `cargo check` and Clippy for the fast loop; tests with cargo-nextest (ADR-0180). Automatic rebuild on save uses `bacon` or `cargo watch`, a developer's choice, not pinned.
- **CI:** `Swatinem/rust-cache` (major version 2, referenced by SHA) keeps `target/` and the registry between runs, keyed on the lockfile and the toolchain. sccache (0.21.0) is not added at first: it needs a storage backend and pays off across many jobs or machines; it is the next step if the measured CI time asks for it.
- **Image:** cargo-chef (0.1.78) builds the dependencies in their own Docker layer, so a change of application code does not rebuild 400 crates.
- **Honest numbers to expect,** to measure in the first slice and write in the README: several minutes for a clean release build, well under a minute for an incremental debug build of one crate. None was measured for this spec.

## 6. The production image (ADR-0100, ADR-0082)

ADR-0100 chose the reference's base image by one criterion: Trivy blocks on every finding, fixed or not (ADR-0078), so the final stage must hold as few operating-system packages as possible, pinned by version and digest. The same criterion is applied here.

| Option | Pros | Cons |
| --- | --- | --- |
| **A fully static binary (musl target) on an empty final stage (`scratch`), with mimalloc as allocator (chosen)** | No operating-system package at all, so Trivy has only the application's own crates to report and no base image to follow; the smallest image; no shell | musl's own allocator is slow under threads, so a second allocator is required (mimalloc 0.1.52, MIT; tikv-jemallocator 0.8.0 is the alternative); the unit tests run on glibc while the image is musl, so only the conformance run (every pull request), the smoke journey (merge queue) and the nightly end-to-end run test the shipped binary; the C parts of the dependency tree (the TLS provider, mimalloc) must build for musl on `amd64` and `arm64`, to verify in the first slice |
| The Alpine image the reference uses, with a musl binary | One base image for every backend to follow and patch; a shell to debug with | Operating-system packages again, for a debugging comfort the operations commands already give |
| A glibc binary on `gcr.io/distroless/cc-debian13` | The same C library in tests and in production; the system allocator is good | Debian packages with findings that have no fix, the reason ADR-0100 left `python:slim`; ADR-0100 already set distroless aside for its moving tags |

- Multi-stage build from the repository root: Node builds the frontends; a Rust stage builds the dependencies with cargo-chef, then the binary with `cargo auditable`; the final stage holds the binary and the built files of the web application and of the backoffice, and nothing else. The email layout templates (the Rust backend's own) and the shared catalogs of `contract/emails/` are compiled into the binary (RUST-D14), so `contract/emails/` is part of the build context. The build context is the same allow-list as ADR-0100.
- Exec form, a numeric account with no rights, no `HEALTHCHECK`, as ADR-0100.
- TLS is rustls everywhere, with root certificates compiled in or copied as one file, so the image needs no OpenSSL and no certificate package.
- One image, several commands (`serve`, `worker`, `backoffice`, `migrate`, the required set of `contract/commands.md`), as the base. The migrations are embedded in the binary (ADR-0173), so the release step runs `app migrate` from the same image.
- If the static build proves impractical (a dependency that does not build for musl), the fallback is the Alpine option, which keeps the same target.

**Depends on:** ADR-0012, ADR-0013, ADR-0014, ADR-0035, ADR-0038, ADR-0078, ADR-0080, ADR-0082, ADR-0094, ADR-0095, ADR-0100, ADR-0123, ADR-0125, ADR-0178, ADR-0180.

## Sources

- [Rust 1.100.0 release notes (unused dependencies reported by Cargo, `min-publish-age`)](https://blog.rust-lang.org/2026/11/12/Rust-1.100.0/)
- [Rust 1.85.0 and the 2024 edition](https://blog.rust-lang.org/2025/02/20/Rust-1.85.0/)
- [Clippy, lint groups and configuration](https://doc.rust-lang.org/clippy/lints.html)
- [The Cargo Book, the `[lints]` and `[workspace.lints]` tables](https://doc.rust-lang.org/cargo/reference/workspaces.html)
- [cargo-deny](https://embarkstudios.github.io/cargo-deny/) (0.22.3)
- [OSV-Scanner, supported lockfiles (Cargo.lock)](https://google.github.io/osv-scanner/supported-languages-and-lockfiles/)
- [Trivy, Rust coverage (Cargo.lock and cargo-auditable binaries)](https://trivy.dev/latest/docs/coverage/language/rust/)
- [GitHub changelog, CodeQL for Rust generally available](https://github.blog/changelog/2025-10-14-codeql-scanning-rust-and-c-c-without-builds-is-now-generally-available)
- [Renovate, cargo manager](https://docs.renovatebot.com/modules/manager/cargo/)
- [mise, Rust](https://mise.jdx.dev/lang/rust.html)
- [Distroless images (Debian 13)](https://github.com/GoogleContainerTools/distroless)
- [cargo-chef](https://github.com/LukeMathWalker/cargo-chef), [Swatinem/rust-cache](https://github.com/Swatinem/rust-cache), [sccache](https://github.com/mozilla/sccache)
- [Tweag, static linking with musl and mimalloc (2023)](https://www.tweag.io/blog/2023-08-10-rust-static-link-with-mimalloc)
- [cargo-vet](https://mozilla.github.io/cargo-vet/)

## Consolidation notes

Changed on 2026-12-14 to follow the rulings of `RECONCILIATION.md`, a file that is not in the repository.

- **R22:** license additions are dated amendments of ADR-0094, made with the first `Cargo.lock`; the owner's question on amending an accepted record is noted. `webauthn-rs` (MPL-2.0) named.
- **R9:** the image no longer copies shared email template files; the Rust templates and the shared catalogs are compiled into the binary.
- **R12:** which runs test the shipped musl binary (conformance on every pull request, smoke journey in the merge queue, end-to-end nightly).
- **R10:** the image's commands are the required set of `contract/commands.md`.
- **R20:** ADR-0170 became ADR-0123 and ADR-0125 in "Depends on".
- **Not changed:** the compilation cache in CI (`Swatinem/rust-cache`) answers ADR-0123 (*Build time*), which leaves to the Rust spec how CI caches compilation.
