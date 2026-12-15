# feat(backend): add the gettext catalogs of the emails and a check of them

- **Task ID:** 2026-12-14-2359Z_none_email-catalogs
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 24 of 24 on build/services-and-roles, base feat/email-outbox
- **Feature flag:** none

## Context
The server's email texts now have their gettext catalogs (ADR-0076). `platform/email/locale/` holds `messages.pot`, the English source texts with `%(name)s` parameters, a `messages.po` for English and for French under `<language>/LC_MESSAGES/`, and `languages.json` marking English reviewed and French as a draft, as the frontend does. `mise run lint` now runs `repo_checks.po_catalogs`, which fails on a text missing from a catalog, a stale one that the template no longer has, an empty or fuzzy translation, a parameter or plural-form mismatch, a language with a catalog that the frontend's settings do not declare (or the reverse), and a language with no status. Templates, their rendering and the language choice for a recipient are not part of this change.

## Decisions made during the work
- To confirm: the check is a small stdlib-only parser in the `scripts` project, next to the JSON catalog check, not Babel. That project has no dependency and nothing renders emails yet. The alternative is adding Babel (named by ADR-0076) to `scripts` or to the backend now; the parser covers the syntax the check needs (plurals, split strings, `fuzzy`) and can be swapped later.
- To confirm: the catalogs hold one message, the footer line shared by every email, because no template exists yet and a check needs a real text. It is replaced or joined by the first template's texts.
- To confirm: the languages come from the frontend's settings file, so one list of enabled languages governs both sides, and English also has a `.po` (msgstr equal to msgid) so that every language is checked the same way.
- To confirm: the layout is the Babel and gettext standard (`<language>/LC_MESSAGES/messages.po`) with no compiled `.mo`; compiling is for the rendering change.

## Open points
- Context (`msgctxt`) and `#~` obsolete entries are ignored by the check; the plural-form count is only checked to be at least two for a plural source.
- The Jinja2 and Babel dependencies are still to be added with the first template.

## How to check
From a fresh checkout: `mise run lint` (it runs the catalog check), and `uv run --locked --project scripts pytest scripts/tests/test_po_catalogs.py`. For a fault by hand, delete the `msgstr` of the footer in `fr/LC_MESSAGES/messages.po` and run `uv run --locked --project scripts python -m repo_checks.po_catalogs check`.

## Verification
`mise run lint` and `mise run typecheck` pass. The scripts tests pass (639 passed), among them the 20 of `test_po_catalogs.py`, each of which makes one deliberate fault (missing, stale, reworded source, empty, empty plural form, fuzzy, parameter mismatch, missing plural form, malformed line, undeclared language, missing status, missing template) and sees exactly it named, and one that the committed catalogs agree. No red-test gate: the tests were written with the code and no spec applies. No separate review round was run; the backend tests were not run since no backend code changed.
