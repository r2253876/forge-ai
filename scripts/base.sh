#!/usr/bin/env bash
# Base layer: apply (or plan) the always-on resources in both clouds.
#   scripts/base.sh apply | plan | destroy
# destroy removes the base layer (identities, Key Vault, Azure OpenAI, budgets); state storage stays.
source "$(dirname "$0")/lib.sh"
# ID-based OIDC subject prefix (written by ci-env.sh in CI; empty on a laptop)
prefixes_json() { [ -n "${GH_OIDC_SUBJECT_PREFIX:-}" ] && printf '["%s"]' "$GH_OIDC_SUBJECT_PREFIX" || printf '[]'; }
need terraform az aws
ACTION="${1:-apply}"
if [ "${AZ_OPENAI_ENABLED:-true}" = "true" ]; then
  log "Azure OpenAI: ENABLED - ${AZ_OPENAI_MODEL:-gpt-5-mini} ${AZ_OPENAI_MODEL_VERSION:-2025-08-07} in ${AZ_OPENAI_LOCATION}"
else
  log "Azure OpenAI: disabled (set repository variable AZ_OPENAI_ENABLED=true to create it)"
fi

AZ_VARS=(-var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP" -var "github_repo=$GITHUB_REPO"
         -var "location=$AZ_LOCATION" -var "openai_location=$AZ_OPENAI_LOCATION"
         -var "tf_state_storage_account=$TF_STATE_SA" -var "monthly_budget=$AZURE_BUDGET"
         -var "openai_enabled=${AZ_OPENAI_ENABLED:-true}"
         -var "openai_model={name=\"${AZ_OPENAI_MODEL:-gpt-5-mini}\",version=\"${AZ_OPENAI_MODEL_VERSION:-2025-08-07}\",sku=\"${AZ_OPENAI_SKU:-GlobalStandard}\",capacity=${AZ_OPENAI_CAPACITY:-20}}"
         -var "github_oidc_subject_prefixes=$(prefixes_json)")
AWS_VARS=(-var "owner_email=$OWNER_EMAIL" -var "github_repo=$GITHUB_REPO" -var "region=$AWS_REGION"
          -var "tf_state_bucket=$TF_STATE_BUCKET" -var "monthly_budget=$AWS_BUDGET"
          -var "existing_github_oidc_provider_arn=${AWS_GH_OIDC_PROVIDER_ARN:-}"
          -var "github_oidc_subject_prefixes=$(prefixes_json)")

log "base layer (Azure)"
tf_init_azure "$ROOT/infra/base/azure" "base-azure.tfstate"
log "base layer (AWS)"
tf_init_aws "$ROOT/infra/base/aws" "base-aws.tfstate"

if [ "$ACTION" = "plan" ]; then
  terraform -chdir="$ROOT/infra/base/azure" plan "${AZ_VARS[@]}"
  terraform -chdir="$ROOT/infra/base/aws" plan "${AWS_VARS[@]}"
  exit 0
fi

if [ "$ACTION" = "destroy" ]; then
  if [ -n "$(az group list --query "[?starts_with(name, 'rg-forge-lab-') || starts_with(name, 'rg-forge-showcase-')].name" -o tsv)" ]; then
    die "an environment is still running — run make down first (the stacks read the base layer)"
  fi
  terraform -chdir="$ROOT/infra/base/aws" destroy -auto-approve "${AWS_VARS[@]}"
  terraform -chdir="$ROOT/infra/base/azure" destroy -auto-approve "${AZ_VARS[@]}"
  log "base layer deleted. Key Vault and the Azure OpenAI account stay soft-deleted (no charge)."
  log "Before the next make base-up, purge the OpenAI account (its name is reused):"
  log "  az cognitiveservices account list-deleted -o table; az cognitiveservices account purge -l <region> -g rg-forge-base -n <name>"
  exit 0
fi

terraform -chdir="$ROOT/infra/base/azure" apply -auto-approve "${AZ_VARS[@]}"
terraform -chdir="$ROOT/infra/base/aws" apply -auto-approve "${AWS_VARS[@]}"

AZ_OUT="$(terraform -chdir="$ROOT/infra/base/azure" output -json)"
AWS_OUT="$(terraform -chdir="$ROOT/infra/base/aws" output -json)"
cat <<OUT

Base layer is up (idle cost: about \$1-6/month).

Add these to GitHub → Settings → Secrets and variables → Actions → Variables:
  AZ_TENANT_ID            $AZ_TENANT_ID
  AZ_SUBSCRIPTION_ID      $AZ_SUBSCRIPTION_ID
  AZ_GH_PLAN_CLIENT_ID    $(jq -r .gh_plan_client_id.value <<<"$AZ_OUT")
  AZ_GH_DEPLOY_CLIENT_ID  $(jq -r .gh_deploy_client_id.value <<<"$AZ_OUT")
  AWS_GH_PLAN_ROLE_ARN    $(jq -r .gh_plan_role_arn.value <<<"$AWS_OUT")
  AWS_GH_DEPLOY_ROLE_ARN  $(jq -r .gh_deploy_role_arn.value <<<"$AWS_OUT")
  (plus every other value from forge.env: AZ_LOCATION, AWS_REGION, OWNER_EMAIL, ADMIN_IP, ...)

Optional, for Backstage to create repos (Phase 2):
  az keyvault secret set --vault-name $(jq -r .key_vault_name.value <<<"$AZ_OUT") --name github-token --value <token>
OUT
