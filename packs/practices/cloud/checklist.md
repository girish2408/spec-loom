# Cloud review checklist

- [ ] well-architected.md covers every pillar with decisions and proofs.
- [ ] Workload/managed identity only; no keys; no wildcard or Owner/Editor roles.
- [ ] Databases private; WAF in front of public apps; TLS 1.2+.
- [ ] Multi-AZ production; PITR backups; RPO/RTO stated; restore tested and dated.
- [ ] Infracost in the PR; budgets and alerts; tags on everything; autoscaling limits.
- [ ] Allowed regions only; sustainability choices recorded.
