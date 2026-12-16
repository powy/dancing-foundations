# Emails

The texts of the emails, shared by every backend (CTR-R23, ADR-0076, ADR-0123). The layout templates stay in each backend.

| File | What it is |
| --- | --- |
| `messages.pot` | The English source texts. Every language's catalog holds exactly these. |
| `<language>/LC_MESSAGES/messages.po` | One catalog per language declared in `frontend/project.inlang/settings.json`. |
| `languages.json` | The status of each language: `reviewed`, or `draft, not reviewed`. |
| `<email>.md` | The description of one email, below. |

A text uses named values only (`%(name)s`), no logic. An agent that adds a text adds it to the template, to every catalog and to an email description in the same change.

## Description of an email

One file per email, named for the email (`sign-up-confirmation.md`). It has a title line, free text saying when the email is sent and who receives it, one `Link:` line and one line per message:

```
Link: <the exact form of the link, with the named values in braces, or none>

- "<the source text, as in messages.pot>" | values: <named value>, <named value>
```

`values: none` when the text has no named value. `mise run lint` (`repo_checks.po_catalogs`) fails when a described text is not in the template, when its values differ from the text's parameters, when a text of the template is in no description, and when a description has no `Link:` line or no message. A text used by every email (`footer.md`) is described once.
