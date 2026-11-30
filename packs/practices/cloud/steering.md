Write `docs/spec/well-architected.md` with one section per pillar of the chosen cloud's framework (AWS: operational
excellence, security, reliability, performance efficiency, cost optimisation, sustainability; Azure: reliability,
security, cost optimisation, operational excellence, performance efficiency; Google Cloud: the same areas plus
system design). For each: the decisions taken and the check that proves them.

**Identity.** Workloads use workload identity / managed identity / IAM roles for service accounts — never access
keys, service-account key files or client secrets. Least privilege: scoped roles, no `*` actions, no Owner/Editor.

**Networking.** Databases and caches are private (private endpoints / PrivateLink / Private Service Connect; public
network access off). Public apps sit behind a WAF (AWS WAF, Azure Front Door/App Gateway WAF, Cloud Armor). TLS 1.2+.

**Reliability.** Production is multi-AZ / zone-redundant by default. Databases have automated backups with
point-in-time restore. `nfr.md` states RPO and RTO; the runbook has a disaster-recovery procedure and the date of the
last tested restore.

**Cost.** Run Infracost on every infrastructure change and put the estimate in the pull request; budgets with alerts
at 50/80/100%; tags (`owner`, `env`, `cost-center`, `app`) on every resource; autoscaling with sane minimums and
maximums; rightsizing notes after the first month.

**Data residency.** Only the regions the guardrail pack allows; backups and replicas stay in them.

**Sustainability.** Prefer ARM instances (Graviton/Ampere/Cobalt) where the stack supports them, scale to zero for
idle environments, lower-carbon regions when the residency rules allow.

**Targets.** Kubernetes (AKS, EKS, GKE, OpenShift), Cloud Run, Azure Container Apps, and serverless (Lambda, Azure
Functions, Cloud Run functions) each have a cloud pack in `packs/clouds/` with their identity and networking defaults.
