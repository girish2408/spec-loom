**Pyramid per stack.** Many fast unit tests on the domain (pytest, Vitest/Jest, JUnit 5, xUnit, go test, Swift
Testing, flutter_test, cargo test, PHPUnit, RSpec); integration tests against real dependencies with Testcontainers
(databases, queues, caches — no in-memory fakes for things you deploy); consumer-driven contract tests with Pact
between every front end / client service and the API they call (the provider verifies the pacts in CI); a small set
of end-to-end tests — one per user story — with Playwright (web) or Maestro (mobile).

**Mutation testing.** Run it on the core domain code (not the whole repo): mutmut (Python), Stryker (TypeScript),
PIT (Java/Kotlin), Stryker.NET, go-mutesting or gremlins (Go), cargo-mutants (Rust), Infection (PHP). Start the
threshold at 60% and raise it; surviving mutants in money, permissions or data integrity code are bugs in the tests.

**Non-functional tests are gates, with per-stack defaults.** Accessibility (axe with WCAG 2.2 AA tags in the e2e
suite, Pa11y on key pages), visual regression (Playwright `toHaveScreenshot`), performance (a k6 script with
`thresholds`, run against the live environment by the performance gate), security (OWASP ZAP baseline by the DAST
gate; Schemathesis contract fuzzing by the contract gate; an allowed and a denied test for every role-protected
endpoint).

**Integrity.** Never skip, delete or weaken a test to make the build pass — the test-integrity gate compares with the
start of the run. No `.only`/`fit` left behind. Tests are deterministic: fixed clocks and seeds, no sleeps, no order
dependence, no network to third parties (use contract stubs).
