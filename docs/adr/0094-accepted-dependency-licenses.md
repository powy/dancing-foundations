# ADR-0094: Accepted licenses of dependencies, and corrections of the scanner's data

- **Status:** Accepted
- **Date:** 2026-12-09
- **Topic:** Tooling, CI/CD and license
- **Related:** completes ADR-0039 (the list it announces) and ADR-0078 (what counts as an exception)

## Context

ADR-0039 has CI refuse a dependency whose license is outside a list of accepted licenses, with the license option of OSV-Scanner, and leaves the list to be written. ADR-0078 gives every exception to a security check a precise scope, a reason and an expiry date.

The first scan of a real lockfile (16 packages) showed three cases the two records do not settle:

- one package under MPL-2.0, a license that is not permissive (`pathspec`, which the type checker needs);
- one package the scanner reports as "non-standard" while its license file is the BSD 3-Clause text (`colorama`);
- the repository's own package, never published, for which the scanner knows no license.

## Decision

**Accepted licenses.** MIT, MIT-0, 0BSD, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, PSF-2.0, Python-2.0, BlueOak-1.0.0, Unlicense, Unicode-3.0 and Zlib (both added on 2026-12-25) and MPL-2.0.

- All but the last are permissive: they ask to keep a notice, at most. Blue Oak Model License 1.0.0 is a permissive license of the same kind as ISC (the frontend's lockfile holds two packages under it); the Unlicense dedicates the code to the public domain (one package).
- MPL-2.0 is a weak copyleft whose obligations stop at the files of the dependency itself. Used unmodified, it only asks that its source stay available to whoever receives a copy; it puts no condition on the code that uses it.
- Unicode-3.0 (added on 2026-12-25, with the first Rust lockfile) is a permissive license of the same kind as MIT: it asks to keep its notice. `unicode-ident`, which Rust's code generation libraries need, holds tables of the Unicode data files and is under `(MIT OR Apache-2.0) AND Unicode-3.0`.
- Zlib (added on 2026-12-25, with the Rust database library) is a permissive license: it asks not to misrepresent the origin of the source, and no notice in a binary. `foldhash`, a hash function that SQLx needs, is under it.
- The list is the `--licenses` option of the `scan:dependencies` task in `mise.toml`, repeated in `backend-rust/deny.toml`; a test keeps the two equal. A license is added by a pull request that says why, and this record is completed by the same pull request.
- Strong copyleft (GPL, AGPL, LGPL) and licenses that are not open source are not in the list. A project that needs one records its own decision.

**A correction is not an exception.** When the scanner's data on a package is missing or wrong, `osv-scanner.toml` states the package's real license (`license.override`), with a reason.

- A correction ignores nothing: the stated license still has to be in the list. It carries a reason and no expiry date.
- A correction names its package. The scanner applies an entry without name to every package, which would switch the license check off; the check of the exception files refuses it.
- Ignoring a package, its vulnerabilities or its license is an exception, with a reason and an expiry date (ADR-0078).

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **Permissive licenses and MPL-2.0; corrections with a reason and no date (chosen)** | The packages in use pass without a standing exception; a date is kept for what is really ignored | One weak copyleft license to understand; a correction is not looked at again unless someone reads it |
| Permissive licenses only, a dated exception for each MPL-2.0 package | The shortest list | The exception is renewed for as long as the package is used, with nothing new to judge: the habit of renewing without reading |
| An expiry date on corrections too | Someone looks again at each date | A package's license rarely changes; when the scanner's data becomes right, the correction is merely redundant |
| A dedicated license tool | More license data sources | One more tool; ADR-0039 keeps it for the case where the scanner's option does not fit, and it fits |

## Consequences

- A new dependency under a license outside the list fails CI on the pull request that adds it. The choices are another dependency, a dated exception, or a pull request that adds the license here.
- A correction applies to every version of its package. If a later version changes license while the scanner's data stays wrong, nothing notices; the reason of each correction says what was read, so it can be read again when the package is updated.
- The scanner takes license data from deps.dev: the scan needs the network, and a package the service does not know needs a correction.

**Depends on:** ADR-0039, ADR-0078.

## Sources

- [OSV-Scanner: configuration](https://google.github.io/osv-scanner/configuration/)
- [Mozilla Public License 2.0, section 3](https://www.mozilla.org/en-US/MPL/2.0/)
