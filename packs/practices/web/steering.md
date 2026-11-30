**Performance.** Budgets at p75: LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1. Put them in `lighthouserc.json` (assertions)
and run Lighthouse CI in the pipeline; add a bundle budget with size-limit. Server-render or statically render where
the framework allows; lazy-load below-the-fold code and images; every `<img>` has width/height (or the framework's
image component) and `loading="lazy"` unless it is the LCP image.

**Accessibility (WCAG 2.2 AA).** Semantic HTML first: buttons and links, labels on every input, one `<h1>`, landmarks,
`lang` on `<html>`. New in 2.2: targets ≥ 24×24 px, focus not hidden by sticky headers, no drag-only interactions,
no cognitive tests at sign-in, consistent help. Run axe in the Playwright tests with tags
`wcag2a, wcag2aa, wcag21aa, wcag22aa`, and Pa11y CI (`.pa11yci`) over the key pages. Keyboard-test every flow.

**Security.** Strict CSP with nonces or hashes — no `'unsafe-inline'`/`'unsafe-eval'` for scripts;
`require-trusted-types-for 'script'` where the framework supports it. HSTS, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: strict-origin-when-cross-origin`, `frame-ancestors 'none'`. Never render untrusted HTML without
DOMPurify. Session tokens live in `HttpOnly; Secure; SameSite` cookies, never in localStorage.

**Design system.** Components read design tokens (`docs/spec/contracts/design-tokens.json`) for colour, spacing,
type and radius; no hard-coded hex values. Breakpoints are defined once. Support dark mode via
`prefers-color-scheme` plus a toggle. Every text string comes from translation files; right-to-left locales set
`dir="rtl"` and use logical CSS properties.

**Public apps** (`public` option): unique title and description, canonical URL, Open Graph and Twitter tags, structured
data where relevant, `robots.txt` and a sitemap. **PWA** (`pwa` option): manifest, service worker with an offline
page, cache-first for static assets and network-first for API data.

**State and data fetching.** One data-fetching layer with caching and invalidation (React: TanStack Query or server
components; Angular: signals + resources or NgRx for complex state; Vue: Pinia + TanStack Query). Local UI state stays
local; no global store for server data.

**Tests.** Component tests with Testing Library; end-to-end with Playwright; visual regression with
`toHaveScreenshot()` on key screens (light, dark, RTL, mobile width).
