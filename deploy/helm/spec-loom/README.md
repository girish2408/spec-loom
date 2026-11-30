# SpecLoom Helm chart

```bash
kubectl create namespace specloom
kubectl -n specloom create secret generic spec-loom \
  --from-literal=DATABASE_URL='postgresql+psycopg://user:pass@host:5432/specloom'
kubectl -n specloom create secret generic spec-loom-worker \
  --from-literal=SPECLOOM_SECRET_KEY="$(openssl rand -hex 32)"   # worker only: the API never sees it
helm upgrade --install specloom deploy/helm/spec-loom -n specloom -f my-values.yaml --atomic --wait
```

| What | How |
|---|---|
| Upgrades | A pre-upgrade hook runs `specloom migrate`; workers drain leased runs for up to 5 minutes; other workers adopt orphaned runs. |
| Scale | Workers autoscale (HPA, CPU) between `worker.autoscaling.minReplicas` and `maxReplicas`. |
| Database HA | Managed PostgreSQL (recommended), or `postgres.cloudnativepg.enabled` for a 3-instance CloudNativePG cluster with synchronous replication and object-store backups. |
| Backups | Nightly `pg_dump` CronJob (14 kept) on top of the provider's point-in-time recovery. Restore: `pg_restore --clean --no-owner -d "$URL" specloom-<ts>.dump`, then `specloom migrate`. |
| Sandbox engine | docker-in-docker over TLS; privileged — run it on a dedicated tainted node pool or with a sandboxing runtime (sysbox / Kata) via `sandboxEngine.runtimeClassName`. |
| Identity | `config.SPECLOOM_AUTH=oidc` with your Entra ID / Okta app; SCIM token in the Secret. |
