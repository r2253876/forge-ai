# Forge AI

An **internal developer platform with AI built in**, running on **Azure AKS + AWS EKS**.
Developers ask for a service, a database or AI access — through Backstage, a simple web UI or
an AI agent — and get it with security, cost tracking and failover already wired in.

Built to be **switched on for a demo and deleted afterwards**: one command up, one command down,
about $1–6/month while switched off.

## How it is organised

```
forge-ai/
├── bootstrap/            one-time: Terraform state storage in Azure and AWS
├── infra/
│   ├── base/azure|aws    ALWAYS ON (~$1-6/month): GitHub OIDC identities, Key Vault, Azure OpenAI, budgets
│   ├── modules/          AKS cluster, spoke network
│   └── stacks/           CREATED AND DELETED per session
│       ├── azure         platform cluster (+ apps cluster, DR cluster, Traffic Manager in showcase)
│       ├── aws           VPC (no NAT) + EKS Auto Mode — showcase only
│       └── federation    AWS IAM trusts the AKS platform cluster → no AWS keys anywhere
├── gitops/               what Argo CD deploys (platform apps, policies, baseline chart)
├── catalog/              Backstage software catalog
├── scripts/              up / down / sweep / status — the whole lifecycle
├── .github/workflows/    PR checks, one-click up/down, nightly teardown
└── Makefile              every step above as `make <target>` (run `make help`)
```

## Modes and cost

| Mode | What runs | Approx. cost |
|---|---|---|
| `make local-up` | kind cluster on your laptop: Argo CD, Kyverno, Crossplane, Backstage, baseline | **$0** |
| switched off | base layer only | $1–6 / month |
| `make up MODE=lab` | 1 AKS cluster runs platform + apps | ~$0.25 / hour |
| `make up MODE=showcase` | platform AKS + apps AKS + EKS (Mumbai) + Traffic Manager | ~$0.55 / hour |
| `make dr-up` | showcase + DR AKS in India South Central (Hyderabad) | ~$0.65 / hour |

Details and what to watch: [docs/cost.md](docs/cost.md).

## Quick start

Full walkthrough with prerequisites: **[docs/setup.md](docs/setup.md)**. The complete build, test and cost guide
is **Forge-AI-Guide.docx** in this folder.

```bash
cp forge.env.example forge.env      # fill in subscription, account, repo, email, your IP
make init-repo && git push          # GitOps reads from your repo (see docs/setup.md)
make local-up                       # $0: the whole platform on a local kind cluster first
make local-down
# then the cloud:
make bootstrap                      # once: state storage
make base-up                        # once: always-on base layer
make up MODE=lab                    # ~15 min
make down MODE=lab                  # deletes everything except the base layer
```

Cost knobs in `forge.env`: `AZ_MONITORING=false` (no Log Analytics), `LAB_SPOT_POOL=false` (one node only),
`AZ_NODE_SIZE` / `AZ_SPOT_SIZE` (node sizes). AKS does not allow B-series VMs for the system node pool.

## Safety nets

- `make down` deletes in order (Crossplane resources → Kubernetes load balancers → Terraform → tag sweep) and prints the session cost.
- **Nightly teardown** at 22:30 IST deletes anything still running (skip with repo variable `FORGE_KEEP_UNTIL`).
- **Budgets** on both clouds email you at 50 / 80 / 100 %.
- Pull requests can only **read** the clouds; creating anything needs the `lab` / `showcase` GitHub environment.

## Build phases

| Phase | Content | Status |
|---|---|---|
| 0–1 | Base layer, up/down automation, clusters on both clouds, cross-cloud identity, Argo CD hub, Crossplane core, Kyverno guard-rails, Backstage + catalog, Traffic Manager | **this commit** |
| 2 | Golden-path templates, own Backstage image with Entra ID sign-in, simple Forge web UI, Crossplane compositions (Azure + AWS) | next |
| 3 | AI gateway (LiteLLM, Presidio, Langfuse, semantic cache) + DocuMind demo app | |
| 4 | Forge Copilot (AI platform agent) | |
| 5 | Kargo promotion, Argo Rollouts canaries, Kyverno image signatures enforced | |
| 6 | SLOs, auto-remediation runbooks, AI incident notes, OpenCost, chaos tests | |

See [docs/architecture.md](docs/architecture.md) for the design and the decisions behind it.
