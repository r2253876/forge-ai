# Architecture

## Picture

```
            ┌──────────── Platform cluster (AKS, Central India) ────────────┐
 Developers │ Backstage · Forge web UI · Forge Copilot                      │
 (Entra ID) │ Argo CD hub · Crossplane · Kyverno · (Kargo, OpenCost later)  │
            └──────┬───────────────────────┬───────────────────────┬────────┘
                   ▼                       ▼                       ▼
          Apps AKS (Central India)   EKS Auto Mode (Mumbai)   DR AKS (Hyderabad, on demand)
                   └──────── Azure Traffic Manager: priority 1 → 2 → 3 ────────┘
```

In **lab** mode the platform cluster also runs the apps (label `forge.io/apps: "true"`).

## Identity: no stored credentials anywhere

| Who | How it authenticates |
|---|---|
| GitHub Actions → Azure / AWS | OIDC federation. Pull requests get **read-only** identities; creating anything needs a GitHub *environment* (`lab`, `showcase`, `teardown`). The Azure deploy identity may only grant a fixed list of roles (RBAC condition) — never Owner. The AWS deploy role may only manage IAM named `forge-*`. |
| Argo CD → AKS apps / DR clusters | Azure Workload Identity (`argocd-k8s-auth azure`), role *AKS RBAC Cluster Admin* on those clusters only. |
| Argo CD → EKS | AWS IAM trusts the **AKS platform cluster's OIDC issuer** (`infra/stacks/federation`). The Argo CD pods exchange their Kubernetes token for short-lived AWS credentials; an EKS access entry maps that role to cluster admin. |
| Crossplane → Azure | Workload Identity, Contributor on **one** resource group (`rg-forge-<mode>-crossplane`). |
| Crossplane → AWS | Same federation, IAM policy limited to `forge-xp-*` databases and buckets. |
| AI gateway → Azure OpenAI | Workload Identity, *Cognitive Services OpenAI User*. Key authentication is disabled on the account. |

## How a cluster gets its configuration

`scripts/register-clusters.sh` creates one Argo CD cluster secret per cluster. **Labels** say what the
cluster is (`forge.io/platform`, `forge.io/apps`, `forge.io/dr`, `forge.io/cloud`); **annotations** carry
the values that differ per run (identity client IDs, resource group names, OpenAI endpoint).
ApplicationSets select clusters by label and template the annotations into Helm values — so there are
no per-cluster files in Git, and a freshly created environment configures itself.

## Decisions

| Decision | Why |
|---|---|
| Base layer vs. per-session stacks | Pay only while using it; keep things that are slow or awkward to recreate (identities, Key Vault names, OpenAI quota). |
| No NAT gateway, public subnets on AWS | ~$33/month each when idle. Nodes still have no inbound access (NSG / security groups); cluster APIs allow only your IP and the Argo CD hub. |
| EKS Auto Mode | AWS manages nodes, load balancers and storage drivers — less to build, and Spot pools come from GitOps. |
| Istio on both clouds (AKS add-on, upstream charts on EKS) | One traffic language for canaries, mTLS and ingress across clouds. |
| Traffic Manager instead of Front Door | DNS-based failover is enough for a demo and costs cents; Front Door has a monthly base fee. |
| Crossplane resources in a Terraform-owned resource group | Even if a database is forgotten, `terraform destroy` deletes its resource group. |
| India South Central for DR | South India has no availability zones; India South Central (Hyderabad, 2026) has three. |

## Known limits of Phase 1

- Backstage runs the upstream image with an in-memory database and no sign-in; reach it with `kubectl port-forward`. Phase 2 brings our own image with Entra ID sign-in and golden paths.
- Crossplane core only; providers and compositions arrive in Phase 2 (provider versions to be pinned then).
- Kyverno image verification is in Audit mode until Phase 5.
- EKS ingress is open to the internet (only the health page is served); Azure ingress is limited to your IP and Traffic Manager probes.
- Not tested against live clouds from the build environment — the first `make up` is the real test. Every script is safe to re-run, and `make down` cleans up partial runs.
