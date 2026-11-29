# <Product name> — Test Plan

## Strategy
| Level | What | Tool | Owner | Gate |
|-------|------|------|-------|------|
| Unit | business rules | <stack tool> | build lanes | g.tests |
| Contract | API vs OpenAPI | <tool>, Schemathesis | backend | g.contract |
| End-to-end | each user story | <Playwright / Maestro> | QA | g.trace, g.tests |
| Performance | NFR thresholds | k6 | SRE | g.perf |
| Security | scans, abuse cases | <scanner> | security | g.security |

## Coverage matrix
| Story | Test file | Level | Status |
|-------|-----------|-------|--------|

## Environments and data
<Where tests run, how data is created and cleaned up.>

## Entry and exit criteria
<When testing starts; what must be true to release.>
