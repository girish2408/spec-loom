# Architecture review checklist

- [ ] The ADR names the architecture style, the rule that justified it, and what was rejected.
- [ ] Bounded contexts are named; each owns its data; no context reads another's tables.
- [ ] Domain code has no framework imports; the architecture test runs in CI.
- [ ] Each external dependency: timeout, retry policy (idempotent only), circuit breaker, bulkhead.
- [ ] Contract: OpenAPI 3.1, `/v1`, pagination, RFC 9457 errors, 429 + RateLimit headers, ETags where useful; Spectral clean.
- [ ] Events: AsyncAPI document, outbox, consumers idempotent, saga compensations defined.
- [ ] Migrations forward-only; breaking changes split expand/contract; tested against a real database.
- [ ] Personal data classified with retention; tenant isolation proven by a test (multi-tenant).
- [ ] Authorization model and ASVS level written; deny by default.
