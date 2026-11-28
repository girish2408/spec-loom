# Coding steering (Default Secure Pack)

- Follow the stack pack's folder structure exactly; write only inside the globs your task owns.
- Every feature ships with tests: unit tests for logic, contract tests against the frozen API spec, and at least
  one end-to-end path per user story.
- Keep functions small and named for intent. No dead code, no commented-out code.
- Public modules have a short docstring or header comment explaining their purpose.
- Errors are handled explicitly and returned with consistent error shapes (RFC 7807 for HTTP APIs).
- Accessibility: WCAG 2.1 AA for web and mobile UI.
- Update `docs/spec/` when behaviour changes; record new assumptions in `docs/spec/assumptions.md`.
