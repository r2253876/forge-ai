# Setup

## 1. What you need

| Item | Notes |
|---|---|
| Azure subscription | A new account gets $200 credit for 30 days. You need Owner on the subscription (to create the GitHub identities). |
| AWS account | Root user only for setup; create an admin IAM user or SSO profile and put it in `~/.aws/config` as profile `forge`. |
| GitHub repository | Push this folder to a repo you own (private is fine). |
| Tools on your PC | `az`, `aws`, `terraform` ≥ 1.10, `kubectl`, `kubelogin`, `helm`, `jq`, `make`, `bash` (WSL or Git Bash on Windows). Optional: `infracost` (shows the price before each run). |

Check before the DR scene: AKS must be offered in India South Central for your subscription:
`az aks get-versions -l indiasouthcentral -o table`. If it is not, set `AZ_DR_LOCATION` to another region with zones.

## 2. Configure

```bash
cp forge.env.example forge.env
# edit forge.env: subscription/tenant IDs, AWS account ID, GitHub repo, your email, your public IP (curl ifconfig.me)
az login
aws sso login --profile forge     # or: aws configure --profile forge
```

## 3. Try it for $0 first (local mode)

Needs Docker (Docker Desktop with the WSL 2 engine on Windows, 6 GB+ memory), `kind`, `kubectl`, `helm`, `jq`.
Only `GITHUB_REPO` in `forge.env` matters here, and the repo must be pushed (step 4), because Argo CD reads `gitops/` from GitHub.

```bash
make local-up        # ~10 min: kind cluster + Argo CD + Kyverno + Crossplane + Backstage + baseline
make local-status
make local-down
```

Private repo: `export GITHUB_TOKEN=<fine-grained token with read-only Contents>` before `make local-up`.

## 4. One-time cloud setup

```bash
make init-repo     # writes your repo URL into gitops/ and catalog/ (do this first; local mode needs it too)
make bootstrap     # state storage in both clouds (2 min)
make base-up       # base layer (3-5 min) — prints the values to add as GitHub repository variables
```

Then commit and push:

```bash
git init -b main                      # only the first time
git add -A
git update-index --chmod=+x scripts/*.sh bootstrap/*.sh
git commit -m "Configure Forge AI for my repository"
git remote add origin https://github.com/<owner>/forge-ai.git   # only the first time
git pull --rebase origin main         # fails harmlessly on a brand-new empty repo
git push -u origin main
```

In GitHub → Settings → Environments create **lab**, **showcase** (optionally with *Required reviewers*) and **teardown** (no reviewers).
Add the repository variables printed by `make base-up` plus the values from `forge.env`.

## 5. Run it

From your PC:

```bash
make up MODE=lab          # or MODE=showcase, or make dr-up
make status
make down MODE=lab
```

Or from GitHub: **Actions → Forge → Run workflow** (action, mode, DR).

## 6. If something goes wrong

- A failed `make up` leaves a partial environment: run `make down MODE=...` — it is safe on partial runs.
- `make sweep MODE=...` lists anything left over in both clouds without deleting; `scripts/sweep.sh <mode> --delete` removes it.
- Logs of every Terraform run are in `.forge/logs/`.
- `make base-down` removes the base layer too; purge the soft-deleted Azure OpenAI account before the next `make base-up`.
