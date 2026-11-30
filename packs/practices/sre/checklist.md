# SRE review checklist

- [ ] OpenTelemetry traces/metrics/logs with OTEL_* configuration; spans on business operations.
- [ ] JSON logs with trace ids; no personal data or secrets in logs.
- [ ] /livez and /readyz wired to probes.
- [ ] SLOs + error budgets written and as code; burn-rate alerts; dashboards as code.
- [ ] Every alert links to a runbook; rollback steps tested.
- [ ] Fault-injection tests for critical dependencies (chaos option).
