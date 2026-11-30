**Telemetry.** Every service uses the OpenTelemetry SDK with auto-instrumentation for HTTP, database and messaging,
plus manual spans around business operations. Configure through `OTEL_SERVICE_NAME`, `OTEL_EXPORTER_OTLP_ENDPOINT`
and `OTEL_RESOURCE_ATTRIBUTES` — never hard-coded endpoints. Follow the semantic conventions for attribute names.

**Logs.** Structured JSON to stdout, one event per line, with `timestamp`, `level`, `service`, `trace_id`, `span_id`,
`message`. Propagate W3C `traceparent` across HTTP and messages; return the request id in responses. Never log
personal data, secrets, tokens or card numbers — log ids instead.

**Health.** `/livez` (process alive, no dependency checks) and `/readyz` (dependencies reachable, migrations applied).
Kubernetes probes and load-balancer checks use them.

**SLOs.** For each user-facing service write availability and latency SLOs with the error budget in
`docs/spec/slo.md` (for example 99.9% of requests succeed and 95% complete under 300 ms over 28 days). Keep them as
code (OpenSLO or Sloth) under `slo/`, generate multi-window burn-rate alerts, and put dashboards as code in
`dashboards/`. When the budget is spent, reliability work comes before features.

**Runbooks.** Every alert has a runbook link: what it means, how to confirm, how to mitigate, how to roll back,
who to call. `docs/spec/runbook.md` is the entry point.

**Chaos** (`chaos` option). Fault-injection tests with toxiproxy (latency, timeouts, connection resets) for each
critical dependency in the integration suite; Litmus or Chaos Mesh experiments for Kubernetes targets.
