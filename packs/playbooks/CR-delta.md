---
id: CR-delta
title: "Change: spec delta"
role: product-manager
reads: [docs/spec/prd.md, docs/spec/contracts/, "docs/spec/changes/{{change_id}}-intake.md"]
templates:
  "docs/spec/changes/{{change_id}}.md": change-delta.md
required_sections:
  "docs/spec/changes/{{change_id}}.md": ["## ADDED", "## MODIFIED", "## REMOVED"]
done_when:
  - Every change to the PRD, the API contract, the schema and the stories is listed under ADDED, MODIFIED or REMOVED.
  - Each MODIFIED item shows before and after.
  - Contract changes are backwards compatible, or the delta says why not and what clients must do.
  - Write "None." under a heading that has no changes, never leave it empty.
  - For a feature, prd.md (and nfr.md if affected) already contain the change, with existing story ids unchanged and new ids continuing the numbering.
exit_verification:
  - "test -s docs/spec/changes/{{change_id}}.md"
  - "grep -q '^## ADDED' docs/spec/changes/{{change_id}}.md"
---

## Purpose
The delta is the reviewable unit of a change: an approver reads it instead of the whole spec. When the change is
merged, the finalize gate bumps the spec version and the delta becomes history.

## Change control
The requirements were baselined when they were approved (docs/spec/baseline.json). This change request is the only
allowed way to change them. For a feature you also **apply** the delta to prd.md (and nfr.md if affected); when the
change is released SpecLoom re-baselines those files under this CR id and records it in the ledger. For a bug, the
requirements normally do not change — write "None." under each heading unless the bug shows the PRD itself is wrong.

## Steps
1. For each affected area (PRD stories, API operations, schema tables, UX screens, NFRs) list what is added,
   modified or removed.
2. MODIFIED: quote the old text, then the new text.
3. Contract changes: prefer additive changes (new optional fields, new operations). A breaking change needs a new
   version path and a migration note.
4. List data migrations needed for schema changes.
