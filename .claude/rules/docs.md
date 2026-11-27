---
paths:
  - "**/*.md"
---

# Docs

- First person, plain prose, with the reasoning: what I did and why. No jargon, no
  marketing, no checklists where a sentence does.
- No attribution lines and nothing that names a tool that helped write the file. No
  reference to anything a reader of this repo cannot open.
- A module README says what the module is for, its public names, and its extension point
  (which protocol a new class implements). Keep it short and true to the code.
- `docs/state-machines.md` and `openapi.json` are generated (`make state-docs`,
  `make openapi`); change the source and regenerate.
- The spec in `docs/design/` and the plan in `docs/plans/` are the record of the design:
  change them only when the design changes, and say so in the commit.
