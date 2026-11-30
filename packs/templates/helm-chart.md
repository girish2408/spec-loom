# deploy/helm/<product>/ — Helm chart (one chart, one release per environment)

Chart.yaml: apiVersion v2, name <product>, version = app version.
values.yaml (defaults) and values-<env>.yaml (per environment; no secrets — secrets come from the vault via the
Secrets Store CSI driver on AKS or External Secrets on EKS).

templates/ per service:
- deployment.yaml: image by digest, non-root securityContext (runAsNonRoot, readOnlyRootFilesystem,
  allowPrivilegeEscalation: false, drop ALL capabilities), resources.requests/limits, liveness + readiness probes,
  topologySpreadConstraints across zones
- service.yaml (ClusterIP), ingress.yaml with TLS, hpa.yaml (CPU and/or RPS), pdb.yaml (minAvailable: 1)
- serviceaccount.yaml bound to workload identity (AKS) / IRSA or Pod Identity (EKS)
- networkpolicy.yaml: default deny, allow only the ingress controller and the services it calls

Check before committing: `helm lint deploy/helm/<product>` and `helm template … | kubeconform -strict`.
