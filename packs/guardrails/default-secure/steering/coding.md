# Coding steering (Default Secure Pack)

- Follow the stack pack's folder structure exactly; write only inside the globs your task owns.
- Every feature ships with tests: unit tests for logic, contract tests against the frozen API spec, and at least
  one end-to-end path per user story.
- Keep functions small and named for intent. No dead code, no commented-out code.
- Public modules have a short docstring or header comment explaining their purpose.
- Errors are handled explicitly and returned with consistent error shapes (RFC 9457 problem details for HTTP APIs, application/problem+json; RFC 7807 is obsolete).
- Accessibility: WCAG 2.2 AA for web and mobile UI (incl. 2.5.8 target size 24×24 px, 2.4.11 focus not obscured, 3.3.8 accessible authentication).
- Update `docs/spec/` when behaviour changes; record new assumptions in `docs/spec/assumptions.md`.
