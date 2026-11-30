**Architecture style.** Default to a *modular monolith*: one deployable, modules = bounded contexts with their own
schema and a public interface. Choose another style only when its rule applies, and record it in an ADR
(`docs/spec/adr/0001-architecture-style.md`) with the rejected options:
- *Microservices* — independent teams need independent release cadence, or parts need very different scaling/runtime.
- *Event-driven* — many consumers react to the same facts, or work must continue when a downstream is down.
- *Serverless* — spiky or low traffic, short stateless handlers, no long connections.
- *CQRS* — reads and writes have very different shapes or load; never for plain CRUD.

**Structure.** Name the bounded contexts in `docs/spec/architecture.md`. Inside each: domain (pure, no framework
imports) → application (use cases, ports) → adapters (web, database, messaging). Enforce the direction with an
architecture test in the build: import-linter (Python), dependency-cruiser (TypeScript), ArchUnit (Java/Kotlin),
NetArchTest (.NET), go-arch-lint (Go).

**Resilience.** Every outbound call has a timeout. Retries only for idempotent operations, exponential backoff with
jitter, capped. Circuit breaker and a bulkhead (separate pool) per external dependency; write them in the
architecture document. Create/payment endpoints take an `Idempotency-Key`. Publish events with a transactional
outbox; long business flows are sagas with compensations.

**API design.** OpenAPI 3.1 contract first. Version in the path (`/v1`). Paginate every collection (cursor preferred).
Errors are RFC 9457 problem details (`application/problem+json`, with `type`, `title`, `status`, `detail`,
`instance`) — RFC 7807 is obsolete. Declare `429` with `RateLimit` headers. Use ETags (`If-Match`) for safe updates.
Lint the contract with Spectral (`.spectral.yaml` in the repo). Events: AsyncAPI 3.0. gRPC: buf-linted protos.
GraphQL: depth and complexity limits.

**Data.** Versioned, forward-only migrations. Breaking changes use expand/contract across releases (add → backfill →
switch reads → stop writes → drop later). Classify personal data in `docs/spec/data-classification.md` with retention.
Multi-tenant products isolate by tenant id or row-level security. State the caching pattern and consistency choice.
Integration tests use Testcontainers, not mocks or in-memory substitutes.

**Security patterns.** Write the authorization model (RBAC or ABAC) with the role/permission matrix, and choose the
ASVS level (L1 basic, L2 most business apps, L3 high value) in `nfr.md`. Deny by default; check authorization in the
application layer, not only in the UI.
