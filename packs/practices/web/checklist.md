# Web review checklist

- [ ] Lighthouse CI budgets met (LCP, INP, CLS) and bundle budget green.
- [ ] axe (WCAG 2.2 AA tags) and Pa11y pass; keyboard-only walk-through done; targets ≥ 24 px; focus visible.
- [ ] CSP without unsafe-inline scripts; Trusted Types; HSTS and the other headers; no unsanitized HTML; no tokens in localStorage.
- [ ] Design tokens used throughout; dark mode; responsive at phone, tablet, desktop.
- [ ] All strings translated; RTL screens checked when Arabic/Hebrew is a locale.
- [ ] Public app: titles, descriptions, canonical, Open Graph, robots.txt, sitemap. PWA: offline page works.
- [ ] Visual regression snapshots reviewed for intended changes only.
