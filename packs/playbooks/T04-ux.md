---
id: T04
title: UX flows + screen inventory
role: ux-designer
reads: [docs/spec/prd.md, docs/spec/nfr.md]
templates:
  docs/spec/ux.md: ux.md
required_sections:
  docs/spec/ux.md: ["## Flows", "## Screens", "## States", "## Accessibility"]
done_when:
  - Every user story maps to a flow, and every flow step names its screen.
  - The screen inventory gives each screen an id (S01…), platform(s), purpose and the stories it serves.
  - Empty, loading, error and offline states are designed for every screen that shows data.
  - Accessibility notes meet the Org Profile standard (default WCAG 2.2 AA).
exit_verification:
  - "test -s docs/spec/ux.md"
  - "grep -q '^## Flows' docs/spec/ux.md"
---

## Purpose
Builders on web and mobile work in parallel. If they invent their own screens, the product feels like two apps.
This file is the single picture of how a user moves through the product.

## Read first
- prd.md stories and acceptance criteria; nfr.md accessibility and localisation.

## Steps
1. `## Flows`: one flow per main job (sign up, place order…). Numbered steps: screen → action → result. Quote the
   story ids each flow covers.
2. `## Screens`: a table of id | name | platforms | purpose | stories | main components.
3. `## States`: for every data screen describe empty, loading, error, and success states, and what happens offline
   on mobile.
4. `## Navigation`: the top-level structure (tabs, menu, deep links).
5. `## Accessibility`: focus order, labels, contrast, text size, right-to-left if Arabic is in scope.
6. `## Content`: tone of voice, key labels and error messages, so all lanes use the same words.

## Common mistakes
- Only the happy path. Most support tickets come from error and empty states.
- Platform-specific screens with no shared ids: web and mobile then drift apart.
