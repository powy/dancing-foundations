# ADR-0055: File storage in the foundation

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** File storage

| Option | Pros | Cons |
| --- | --- | --- |
| **Storage interface, local and object-storage implementations, and an example feature: item attachments (chosen)** | Almost every product ends up with files (avatar, attachment, import, the data export of C08). Without a model, each agent invents its own storage and access checks, which is where cross-organization leaks come from | More code and tests in the foundation |
| Interface only, no example feature | Less code | The difficult part (database and storage consistency, cleanup) is not demonstrated, while it is the part that needs a model |
| Nothing; decided per project | Lighter foundation | Costly to add properly afterward, and redone by every project |

**What the three parts mean.**

- **The interface** is a Python `Protocol` listing the operations, with rules every implementation must follow. Business code only talks to it, never to S3 or the disk directly:

```python
class FileStorage(Protocol):
    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject: ...
    def read(self, key: str) -> AsyncIterator[bytes]: ...                        # an async generator: no `async` here
    def read_range(self, key: str, start: int, length: int) -> AsyncIterator[bytes]: ...
    async def stat(self, key: str) -> StoredObject: ...                           # real size and metadata
    def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]: ...
    async def copy(self, source_key: str, destination_key: str) -> None: ...
    async def delete(self, key: str) -> None: ...                                 # absent object = not an error
    async def exists(self, key: str) -> bool: ...
    async def signed_url(self, key: str, method: str, expires_in: timedelta) -> str: ...
```

Behavior rules belong to the interface: deleting an absent object is not an error, reading a missing key raises `FileNotFoundInStorage`, `write` returns the size and the content hash.

Each operation is there because a decision needs it: `stat` for the real size of a direct upload (ADR-0058), `read_range` to detect the type from the first bytes without reading the whole object, `list_prefix` for the reconciliation count (ADR-0059), `copy` for the staging key of direct mode (ADR-0058), and `signed_url`, required and no longer "optional, later", for direct mode. An async generator is declared without `async` in a `Protocol`: with it, the signature would describe a coroutine that returns an iterator. The contract test suite covers every operation on both implementations.

- **Two implementations** fulfill it: `LocalFileStorage` writes into a folder on disk (development and tests, no service to run); `ObjectFileStorage` talks to object storage (production, and CI against an emulator). Configuration (`STORAGE_BACKEND`) chooses one at start-up. One contract test suite runs against both, so developing on disk and deploying on object storage behave the same.
- **The example feature** is a vertical slice, from database to screen, meant to be copied like `items` (C03): attachments on an item. It shows once, correctly, what is hard with files: authorization, size limit, type detection, the states of ADR-0059, cleanup and safe download.

**What it adds to the repository.**

| Layer | Additions |
| --- | --- |
| Shared code (`core/storage/`) | The interface, both implementations, configuration, errors; no table (ADR-0003) |
| Platform module (`platform/files/`) | The `files` table, the generic upload and download logic and the cleanup tasks, exposed through `api.py` (ADR-0003) |
| Database | A `files` table: `id`, `organization_id`, `purpose`, `account_id` (account files only), storage key, display name, detected type, size, content hash (empty until computed, for a direct upload: see ADR-0058), state, timestamps; composite foreign key (ADR-0044); a migration |
| Feature (`features/items/`) | An `item_attachments` link table; upload, list, download and delete routes under `/api/orgs/{organization_id}/items/{item_id}/attachments`, checked with `can()` |
| Tasks (ADR-0052) | Cleanup of stale `pending` files; deletion of objects after commit; periodic reconciliation of orphan objects, which counts them and deletes nothing (ADR-0059) |
| Frontend | An attachments area on the item detail page: upload, list, download, delete |
| Configuration | `STORAGE_BACKEND`, bucket, endpoint, region and credentials in `.env.example`; a size limit per use |
| Infrastructure | An S3 emulator in a `storage` compose profile, used by CI and by whoever wants to test S3 locally (ADR-0057) |
| mise tasks | `storage:check`: writes, reads, signs and deletes a test object on the bucket actually configured (ADR-0057) |
| Tests | Contract suite × two implementations; integration tests (non-member gets 404, oversized file cut mid-stream, spoofed type refused, HTML served as a download, interrupted upload cleaned up); one end-to-end journey (attach then download a file) |
| GDPR (C08, C11) | Files are included in the data export (a ZIP archive) and deleted with the organization or the account; the export itself is an account file |
| AGENTS.md | Every file goes through `FileStorage` and the `files` table; no ad hoc storage |

**Conventions of the example feature.**

- **Access:** the `files` table carries `organization_id` with a composite foreign key (ADR-0044); access goes through `OrganizationContext` (ADR-0054) and `can()` (ADR-0045); another organization's file returns 404.
- **Storage keys** are generated by the server (`org/{organization_id}/{file_id}`, or `account/{account_id}/{file_id}` for account files), never derived from the uploaded file name.
- **Type** is detected from the content (file signature), never trusted from the client; an allow-list is defined per use.
- **Safe serving on the single origin.** An HTML or SVG file served inline from the application's origin could run JavaScript with the person's session (stored XSS). Files are therefore served with `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff` and a restrictive content security policy. Inline display is allowed only for a closed list of safe types (raster images, PDF).
- **File name** is kept only as display metadata, sanitized, and encoded properly in the header (RFC 6266).
- **Limits:** a maximum size per use, checked while streaming, and a quota in bytes per organization, since sign-up is open and nothing else bounds what is stored.
  - **What counts:** a `ready` file for its real size, a `pending` one for the size it announced (`files.announced_size_bytes`). An account file does not count, so a full organization never prevents a person from exporting their data (C08); nor does a file marked `deleting`.
  - **When:** at the announcement, and again when the file would become `ready`, with its real size: the announced one is never trusted. Both read the total under a lock on the organization's row, so two uploads never pass the quota together (ADR-0069).
  - **Open uploads** are limited in number too, since an announcement of a few bytes can carry a file as large as its use allows until it is checked. What is in storage can pass the quota by that much for a moment, never what is `ready`.
  - Both numbers are settings. Lowering the quota deletes nothing: the organization stores nothing more until it is under it again.
- **Per project, not in the foundation:** antivirus scanning, EXIF stripping, thumbnails.

**Files that belong to an account.** Some files belong to a person, not to an organization: the data export of C08, which covers several organizations, and an avatar if a project adds one. Without a rule, each would be an exception or stored outside `FileStorage`.

| Option | Pros | Cons |
| --- | --- | --- |
| **Under the personal organization, marked as account files (chosen)** | One table and one scope rule; ADR-0044 and its composite foreign keys unchanged; relies on what C11 guarantees: the personal organization always exists, has exactly one member and cannot be shared, so even a bug reaching an account file through an organization route shows it only to its account; deleted with the personal organization (C08) | The organization is a storage scope here, not a business meaning; the planned conversion of a personal organization (C11) must move account files out (rule 4) |
| Organization optional, account optional, exactly one set | Ownership says what it means; no dependency on the personal organization | An exception to ADR-0044 on a table read by account routes; a nullable scope column is the usual source of cross-organization leaks, since every query must know which case it is in; the composite foreign key is not enforced when the organization is `NULL` |
| A second table, `account_files` | Each table has one non-null scope; no filter to forget | The lifecycle of ADR-0059 (states, cleanup, reconciliation) written twice or made generic over two tables; the most code, for one file type today |

1. **What marks an account file.** Its `purpose` is not `attachment` (in the foundation: `export`; a project may add `avatar`), and `account_id` is set and equals the single member of the personal organization it is stored under. A database check enforces the pairing: an attachment has no account, an account file always has one.
2. **Who serves them.** Only routes under `/api/account/…`, which check that `account_id` is the signed-in account. Organization routes never return them: attachments are reached only through their link tables, such as `item_attachments`.
3. **Storage key** `account/{account_id}/{file_id}`, so an account file is recognizable in the bucket.
4. **Conversion of a personal organization** (planned evolution of C11): account files are reassigned to the new personal organization in the same transaction. Only `organization_id` changes; the key does not contain it.
5. **Deletion.** Account files are deleted with the account, through its personal organization (C08); an export also expires after 7 days (ADR-0079).

The foundation ships one account file: the data export. An avatar is not in the baseline; a project that adds one follows these rules with the purpose `avatar`.

**Order of work.** This is the largest slice after authentication, and it depends on durable background tasks for cleanup and deferred deletion. ADR-0052 and ADR-0053 are settled before it is built.

**Depends on:** ADR-0009, ADR-0044, ADR-0045, ADR-0052, ADR-0053, ADR-0054, ADR-0079, C08, C11.
