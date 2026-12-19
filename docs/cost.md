# Cost

All figures are estimates in USD for Central India / Mumbai; Infracost prints the real number before each run.

## Always on (base layer)

| Item | ~ per month |
|---|---|
| Terraform state (Azure Storage + S3) | < $1 |
| Key Vault, Azure OpenAI (idle), GitHub OIDC identities, budgets | ~$0 |
| Container images on GitHub Container Registry | $0 (ACR Basic would add ~$5) |

## Per session

| Item | ~ per hour |
|---|---|
| Platform AKS node (D4as_v5) + OS disk + load balancer | $0.14 |
| Apps AKS (D2as_v5 + Spot D4as_v5 nodes) + load balancer | $0.21 |
| EKS control plane ($0.10) + Auto Mode nodes | $0.19 |
| DR AKS (only with `make dr-up`) | $0.05–0.10 |
| Logs (capped at 0.5 GB/day), Traffic Manager, tokens | cents |

Lab mode (one cluster, platform + apps): **~$0.25/hour**. Showcase: **~$0.55/hour**. Showcase + DR: **~$0.65/hour**.

## What would get expensive — and how this repo prevents it

| Risk | Prevention |
|---|---|
| Forgetting to switch off | Nightly teardown at 22:30 IST; budget emails |
| NAT gateways (~$33/month idle) | Not used: AKS uses load-balancer outbound, the AWS VPC has public subnets only |
| Load balancers / disks created by Kubernetes on AWS (outside Terraform) | `make down` deletes Services, Ingresses and volumes before `terraform destroy`, then sweeps |
| Databases created by Crossplane | Deleted first and waited on; on Azure they live in a resource group that Terraform deletes anyway |
| GPU nodes | Not created. Run self-hosted models on your laptop (Ollama) |
| Azure Managed Redis, Defender plans, Front Door | Not used in lab/showcase (in-cluster Redis, Traffic Manager instead of Front Door) |
