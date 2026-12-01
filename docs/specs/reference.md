# Learning from a reference system

Requesters can point SpecLoom at a system they own, or have written permission to study: an old app being
modernised, or a client's existing site. SpecLoom drafts the spec from what it sees, and checks the new build against
it.

## Inputs (intake)

| Field | Purpose |
|---|---|
| `reference_urls` | Up to 5 http(s) addresses |
| `reference_images` | A folder of screenshots, under the sources root |
| `reference_permission` | Must be `true` whenever a reference is given. SpecLoom does not recreate other people's products. |
| `reference_check` | `enforce` (default): a mismatch sends the work back. `report`: differences are only listed. |

## Study (gate `g.reference`, wave 0)

A headless browser opens each address and the same-site pages it links to, up to 8. For each page it records, at
390, 768 and 1366 px:

- full-page screenshots
- the title, headings, navigation, actions and labelled form fields
- the language and text direction
- the page colours, font, and the primary button's style

It works **clean room**: only what a visitor can see. It never reads source files, gets past a login, or copies
logos, photos or branding.

Output:

- `docs/spec/reference/summary.md`: the brief
- `docs/spec/reference/pages.json`
- `docs/spec/reference/screens/`: the screenshots

The clarify (T01), stories (T03), UX (T04) and design-token (T10) tasks depend on the study and are told to cover
every reference screen, flow, action and field, or to write the difference down. People approve the drafted spec at
the analysis approval, as usual.

### Network safety

These addresses are always refused:

- link-local and cloud-metadata addresses (169.254.0.0/16, fe80::/10)
- multicast, unspecified and reserved addresses

Loopback and private networks are allowed only when an admin sets `SPECLOOM_REFERENCE_ALLOW_PRIVATE=1`, for example
when the worker runs inside the company network to modernise an internal system.

## Visual check (gate `g.visual.<env>`, after the DAST scan)

The deployed web app is captured the same way, page by page.

**Score per page:**

- 70% structure: are the reference's headings, navigation items, actions and form fields present? Matching ignores
  case and punctuation.
- 30% look: greyscale screenshot similarity at the three widths.

A page that returns an HTTP error counts as a missing screen.

**Pass:** an overall score of at least 80%, with no single page below 65%.

On a failure, the gate lists what doesn't match yet in `docs/quality/visual-check.md`, and sends the work back to
the web build tasks (or only reports, when `reference_check=report`). Two web practice rules cover it:

- `WEB-REF-01`: the visual gate passed
- `WEB-REF-02`: the study is part of the spec

**Requirements:** `pip install 'spec-loom[reference]'` (Playwright and Pillow) and a Chrome or Chromium browser on
the worker. Point `SPECLOOM_CHROME` at it if it isn't on `PATH`.
