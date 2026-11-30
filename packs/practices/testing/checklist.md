# Testing review checklist

- [ ] Unit tests on the domain; integration with Testcontainers; Pact contracts verified by the provider.
- [ ] One end-to-end test per story; suite green with the coverage threshold.
- [ ] Mutation testing on core domain code with a threshold.
- [ ] axe + Pa11y, visual snapshots, k6 thresholds, ZAP, Schemathesis — all green.
- [ ] Allowed/denied authorization tests per protected endpoint.
- [ ] No skipped/deleted tests, no .only; deterministic tests.
