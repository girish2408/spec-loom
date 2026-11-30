---
id: T10
title: Design tokens + component list
role: ux-designer
reads: [docs/spec/ux.md, docs/spec/intake.md]
done_when:
  - design-tokens.json has colour, typography, spacing, radius, shadow and motion tokens, with light and dark values for colours.
  - Text and background colour pairs meet WCAG 2.2 AA contrast (4.5:1 body, 3:1 large text and UI components); interactive targets are at least 24×24 px (2.5.8); focus indicators stay visible (2.4.11).
  - A `components` list names every reusable component from ux.md with its variants and states.
  - Token names are platform-neutral so web and mobile both consume the same file.
exit_verification:
  - "test -s docs/spec/contracts/design-tokens.json"
  - "python3 -m json.tool docs/spec/contracts/design-tokens.json"
---

## Purpose
Web and mobile builders run in parallel. Shared tokens make them look like one product and let a company swap in
its brand without touching code.

## Read first
- ux.md (screens, components, states) and any brand colours from the intake.

## Steps
1. If the intake or the Org Profile gives brand colours, use them; otherwise pick an accessible neutral palette.
2. Colour roles, not raw names: `color.primary`, `color.surface`, `color.text`, `color.danger`… each with
   `light` and `dark`.
3. Typography scale (family, sizes, weights, line heights), spacing scale (4-point), radius, shadows, motion
   durations.
4. `components`: name, purpose, variants (primary/secondary…), states (default, hover, focus, disabled, error,
   loading), tokens used.
5. Check contrast for every text/background pair and record the ratio in `contrast`.

## Common mistakes
- Hard-coded hex values in the component list instead of token references.
- No focus state: keyboard users then cannot see where they are.
