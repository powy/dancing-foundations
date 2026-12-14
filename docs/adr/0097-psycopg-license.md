# ADR-0097: The database driver psycopg is accepted under the LGPL

- **Status:** Proposed
- **Date:** 2026-12-12
- **Topic:** Tooling, CI/CD and license
- **Related:** completes ADR-0094 (accepted licenses) and ADR-0010 (the driver)

## Context

ADR-0010 chooses psycopg 3 as the database driver, and the backend now depends on it. psycopg and its compiled part, `psycopg-binary`, are published under the LGPL-3.0-only. ADR-0094 leaves strong copyleft, LGPL included, out of the accepted list and says that a project that needs one records its own decision. The dependency scan therefore refuses the lockfile.

## Decision

Accept LGPL-3.0-only for `psycopg` and `psycopg-binary`, and for no other package. Until the owner confirms, the scan carries a dated exception for each of the two packages in `osv-scanner.toml` (ADR-0078); once confirmed, the exceptions become corrections without a date and this record completes ADR-0094.

The LGPL asks that the library's own source stay available and that a recipient may replace the library. Used unmodified, as a separate package installed from the lockfile and imported by the application, it puts no condition on the application's code. A production image that ships the package ships it as a package, replaceable, with its license text.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **Accept the license for these two packages (chosen)** | Keeps the driver of ADR-0010, with its one driver for async code and sync tools; the exception is narrow | A copyleft license to read again when the image ships it |
| Add LGPL-3.0-only to the accepted list | No exception to renew | Any later LGPL package passes without anyone reading it |
| A dated exception, renewed | Nothing decided | The habit of renewing without reading (ADR-0094) |
| asyncpg (BSD-style license) | Permissive | Async only; its own API; the reasons ADR-0010 gave against it; sync tools would need a second driver |

## Consequences

- The exceptions end on 2027-03-12; the record is accepted, or the driver changes, before then.
- The production image carries the license text of both packages.

**Depends on:** ADR-0010, ADR-0078, ADR-0094.
