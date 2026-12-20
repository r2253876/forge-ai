# Forge AI — every lifecycle step is one make target. Run `make help`.
# Needs bash (Linux, macOS, WSL or Git Bash on Windows).
SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help
MODE ?= $(shell [ -f forge.env ] && . ./forge.env && echo $${FORGE_MODE:-lab} || echo lab)

.PHONY: help check-env bootstrap base-plan base-up base-down init-repo \
        local-up local-down local-status plan up dr-up down extend status sweep sweep-delete \
        fmt lint validate ci

help: ## Show the targets
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'
	@echo
	@echo "  MODE=$(MODE)   (override: make up MODE=showcase)"

check-env:
	@[ -f forge.env ] || { echo "forge.env missing: cp forge.env.example forge.env and fill it in"; exit 1; }

# ---------------- $0: everything on your laptop (kind) ----------------
local-up: check-env ## $0 — platform on a local kind cluster (Docker needed)
	@bash scripts/local.sh up

local-down: check-env ## Delete the local kind cluster
	@bash scripts/local.sh down

local-status: check-env ## Argo CD apps on the local cluster
	@bash scripts/local.sh status

# ---------------- one-time cloud setup ----------------
bootstrap: check-env ## Once: Terraform state storage in Azure and AWS
	@bash bootstrap/bootstrap.sh

base-plan: check-env ## Show what the base layer would create
	@bash scripts/base.sh plan

base-up: check-env ## Once: always-on base layer (~$$1-6/month)
	@bash scripts/base.sh apply

base-down: check-env ## Delete the base layer too (state storage stays)
	@bash scripts/base.sh destroy

init-repo: check-env ## Once: write your GitHub repo into gitops/ and catalog/
	@bash scripts/init-repo.sh

# ---------------- cloud sessions ----------------
plan: check-env ## Show what make up would create (MODE=lab|showcase)
	@bash scripts/plan.sh $(MODE)

up: check-env ## Create a cloud environment (MODE=lab|showcase)
	@bash scripts/up.sh $(MODE)

dr-up: check-env ## Showcase + DR cluster in India South Central
	@bash scripts/up.sh showcase --dr

down: check-env ## Delete the cloud environment (MODE=lab|showcase)
	@bash scripts/down.sh $(MODE)

extend: check-env ## Give a running session more time: make extend MODE=lab HOURS=2
	@bash scripts/extend.sh $(MODE) $(or $(HOURS),2)

status: check-env ## What is running and for how long
	@bash scripts/status.sh

sweep: check-env ## List leftovers for MODE (no delete)
	@bash scripts/sweep.sh $(MODE)

sweep-delete: check-env ## Delete leftovers for MODE
	@bash scripts/sweep.sh $(MODE) --delete

# ---------------- checks (no cloud access needed) ----------------
fmt: ## terraform fmt on all code
	terraform fmt -recursive infra

lint: ## shellcheck + yamllint + helm lint
	shellcheck -x -S warning scripts/*.sh bootstrap/*.sh
	yamllint -c .yamllint.yaml .
	helm lint gitops/charts/forge-baseline
	helm lint gitops/charts/forge-ai --set openai.endpoint=https://example.openai.azure.com/

validate: ## terraform validate every stack (no backend)
	@for d in infra/base/azure infra/base/aws infra/stacks/azure infra/stacks/aws infra/stacks/federation infra/stacks/aws-selfservice; do \
	  echo "== $$d"; terraform -chdir=$$d init -backend=false -input=false >/dev/null && terraform -chdir=$$d validate || exit 1; \
	done

ci: lint validate ## Everything the PR check runs
	terraform fmt -check -recursive infra
