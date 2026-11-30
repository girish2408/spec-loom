---
id: T18
title: Smoke, scalability + latency tests
role: sre
reads: [docs/spec/nfr.md, docs/spec/contracts/openapi.yaml, docs/spec/prd.md]
done_when:
  - tests/perf/ has smoke.js, scalability.js and latency.js for k6, each reading BASE_URL from __ENV.BASE_URL.
  - Every script defines thresholds taken from nfr.md (default p95 < 500 ms, error rate < 1%).
  - Scripts exercise the main stories' API calls, not only /health.
  - tests/perf/README.md explains how to run each script and what the thresholds mean.
exit_verification:
  - "test -n \"$(ls tests/perf 2>/dev/null)\""
---

## Purpose
The performance gate runs your scripts against the live URL of the first environment. If a threshold fails, the
backend builders get the numbers as feedback. Realistic scripts catch real problems; scripts that only call
`/health` prove nothing.

## Read first
- nfr.md (latency, throughput, users), the API contract (the operations the main stories use).

## Steps
1. smoke.js: 1 virtual user for 1 minute through the main flow. Thresholds: no errors.
2. scalability.js: ramp to the capacity in nfr.md (default 100 virtual users), hold, ramp down.
3. latency.js: steady load at the expected rate; thresholds on p95 and p99 latency and error rate.
4. Use test data the scripts create themselves; never hit real customer data.
5. README.md: how to run, thresholds, how to read the results.

## Common mistakes
- Thresholds missing: the gate cannot fail, so it proves nothing.
- Load tests against production without permission. These run against the first environment only.
