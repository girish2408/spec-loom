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
---

## Purpose
The delta is the reviewable unit of a change: an approver reads it instead of the whole spec. When the change is
merged, the finalize gate bumps the spec version and the delta becomes history.

## Steps
1. For each affected area (PRD stories, API operations, schema tables, UX screens, NFRs) list what is added,
   modified or removed.
2. MODIFIED: quote the old text, then the new text.
3. Contract changes: prefer additive changes (new optional fields, new operations). A breaking change needs a new
   version path and a migration note.
4. List data migrations needed for schema changes.
