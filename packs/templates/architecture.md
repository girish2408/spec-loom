# <Product name> — Solution Architecture

## Context
<Users, the product, external systems.>

```mermaid
flowchart LR
  user((User)) --> web[Web app] --> api[API] --> db[(Database)]
```

## Components
| Component | Responsibility | Lane | Technology (company stack) | Interfaces |
|-----------|----------------|------|----------------------------|------------|

## Data flow
### US-01: <story>
<Component by component, what happens.>

## Security architecture
<Identity, authorisation per role, secrets, encryption, audit logging — mapped to guardrail rules.>

## Deployment
<Environments, what runs where on the target cloud, scaling, backups, promotion staging → production.>

## Quality attributes
| NFR | Target | How the design meets it | How it is tested |
|-----|--------|-------------------------|------------------|

## Risks and trade-offs
<Risk, why accepted.>

## Decisions
- [ADR-0001](adr/0001-<decision>.md) <title>
