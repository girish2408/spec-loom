# Non-functional requirements

Every line has a number. T05 designs for these, T07 sizes for them, T18 tests them.

## Performance
| Measure | Target |
|---------|--------|
| API latency p95 | < 500 ms at <N> concurrent users |
| Page load (largest contentful paint) | < 2.5 s on 4G |

## Capacity
<Users, requests per second, data volume after one year.>

## Availability
| Measure | Staging | Production |
|---------|---------|------------|
| Uptime | best effort | 99.9% |
| RPO / RTO | n/a | <minutes> / <minutes> |

## Security
<From the guardrails and the Org Profile security standard.>

## Accessibility
<Standard from the Org Profile, default WCAG 2.2 AA; languages and right-to-left.>

## Observability
<Logs, metrics, traces, alerts, retention.>
