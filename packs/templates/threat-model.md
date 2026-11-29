# <Product name> — Threat Model (STRIDE)

## Assets
| Asset | Where it lives | Sensitivity |
|-------|----------------|-------------|

## Actors
<Legitimate roles and attackers.>

## Trust boundaries
1. Browser ↔ API
2. Mobile app ↔ API
3. API ↔ database
4. API ↔ third parties
5. CI ↔ cloud

## Threats
| Id | Boundary | STRIDE | Threat | Likelihood | Impact |
|----|----------|--------|--------|------------|--------|
| T-01 | 1 | Spoofing | <threat> | M | H |

## Mitigations
| Id | Threats | Control | Lane | Verified by | Guardrail / ASVS |
|----|---------|---------|------|-------------|------------------|
| M-01 | T-01 | <specific control> | backend | <test or scan> | <ref> |

## Abuse cases
### AC-01 As an attacker I try to <action>
Expected: <blocked how>.

## Residual risk
| Risk | Why accepted | Accepted by |
|------|--------------|-------------|
