# refactor(frontend): take the colors from a shared theme package

- **Task ID:** 2026-12-26-0147Z_none_theme-package
- **Spec / slice:** docs/specs/MOB-mobile-app.md, slice MOB-S2 (part: the theme tokens moved to a shared package)
- **Ticket:** none
- **PR:** none yet · Stack: 6 of 36 on docs/mobile-spec-documents, base docs/mobile-spec-documents
- **Feature flag:** none

## Context
The mobile application is meant to use the same theme as the web application (ADR-0104, ADR-0106), but the web application wrote its colors as Tailwind palette classes in its components. A new workspace package, packages/theme (@app/theme), holds one CSS file that names each of these colors once. The web application's style sheet imports it and its components use the names. The values are the same, so the pages look the same (MOB-R3). The package is linted, checked by the pre-commit hook and copied into the image build. Tailwind now reads class names in frontend/src only, so that a class quoted in a test or a document is not shipped.

## Decisions made during the work
- To confirm: the theme names the six colors the components use, and nothing else.
  The spec speaks of moving the tokens (colors, radius, spacing), but the web application declared none. Spacing, radius and fonts stay Tailwind's own scales. Alternative: restate those scales in the package. Recorded in the agent-log.
- To confirm: `text-muted-foreground`, used in four places and declared nowhere, stays undeclared.
  It has no effect today, and declaring it would gray these texts. Alternative: declare it, as a visible change of its own. Recorded in the agent-log.
- To confirm: the package exists before its second user, the mobile application.
  ADR-0104 (rule 2) creates a package with its second use. The move is made alone so that it can be read as a change of names only. Alternative: make it together with the mobile application. Recorded in the agent-log.
- To confirm: only the light colors exist, since the web application has no dark appearance; the dark set belongs to the change that adds MOB-R25.
- The hover color of the main action has its own token, `primary-hover`. shadcn/ui uses the main color at 90 % opacity instead, which would give another color.

## Findings
- Tailwind drops a class whose token is not declared, without an error. That is how `text-muted-foreground` went unnoticed.
- Tailwind read every file under `frontend/`, tests and documents included: the test's own examples added about 600 bytes of unused rules to the production style sheet, until its source was named.

## Open points
- `cssVariables` is off in `frontend/components.json`, so the shadcn/ui command line should write palette colors in what it copies; `tests/theme.test.ts` then fails until they are replaced. Turning it on was not tried.
- The test does not see a color written as a value, such as `bg-[#fff]`; the sources hold none.
- The test repeats the six values, to prove the look is kept: a project that changes its colors edits them there too.

## How to check
- `mise run test:web`: `frontend/tests/theme.test.ts` compiles the style sheet and checks each token's value.
- `git grep -nE "(neutral-[0-9]|bg-white|text-white)" -- frontend/src` prints nothing.
- `mise run build:web` on this branch and on its base, then compare `frontend/dist/assets/index-*.css`: the names change, the values do not, and `container`, `visible` and `inline`, which nothing used, are gone.

## Verification
The fast check passed; only this paragraph was written after it. Its last line: "every job of the fast check passed; left to GitHub's CI: services,compatibility,e2e (the smoke test ran)". The dependency scan, the image build and the image scan ran. Frontend tests: 187 pass.
Existing frontend tests pass unchanged.
Red tests: the arbiter refused the first version (the test supplied the class names itself, and missed leftover colors and a token declared outside the package), then approved the corrected one. With the palette classes put back in the components, seven cases fail. A deliberate fault in `theme.css` fails its lint.
Review: four reviews (correctness, design, risk, and a general one), then the arbiter: no blocking finding. Corrected: the search for palette colors, which missed `ring-offset-white` and refused `border-spacing-100`, and two comments. The sources Tailwind reads were narrowed after the review, from a note of the arbiter.
General review: done
Size: 22 files, 159 insertions and 12 deletions, without the lockfile, this report and the line of the spec.
