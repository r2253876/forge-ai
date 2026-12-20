#!/usr/bin/env bash
# Show what `make up` would create, without creating anything.
#   scripts/plan.sh lab | showcase [--dr]
# In GitHub Actions the plan summary is also written to the run's summary page.
source "$(dirname "$0")/lib.sh"
need terraform az jq
MODE="${1:-$FORGE_MODE}"; shift || true
DR=false; [ "${1:-}" = "--dr" ] && DR=true
[ "$MODE" = "lab" ] || [ "$MODE" = "showcase" ] || die "mode must be lab or showcase"
az account set --subscription "$AZ_SUBSCRIPTION_ID"
ISTIO_REV="$(az aks mesh get-revisions -l "$AZ_LOCATION" --query 'meshRevisions[].revision' -o tsv | sort -V | tail -1)"
AZ_DIR="$ROOT/infra/stacks/azure"; AWS_DIR="$ROOT/infra/stacks/aws"
AZ_VARS=(-var "mode=$MODE" -var "dr_enabled=$DR" -var "istio_revision=${ISTIO_REV:-unknown}"
         -var "location=$AZ_LOCATION" -var "dr_location=$AZ_DR_LOCATION"
         -var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP" -var "tf_state_storage_account=$TF_STATE_SA"
         -var "platform_vm_size=${AZ_NODE_SIZE:-Standard_D4as_v5}" -var "spot_vm_size=${AZ_SPOT_SIZE:-Standard_D4as_v5}"
         -var "lab_spot_pool=${LAB_SPOT_POOL:-true}" -var "monitoring_enabled=${AZ_MONITORING:-true}"
         -var "extra_api_ips=$(ci_ips_json)"
         -var "extra_cluster_admin_ids=$(admins_json)"
         -var "zones=$(zones_json)")
AWS_VARS=(-var "mode=$MODE" -var "region=$AWS_REGION" -var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP"
          -var "extra_api_cidrs=$(ci_ips_json)")

summary() { # title file
  [ -n "${GITHUB_STEP_SUMMARY:-}" ] || return 0
  { echo "### $1"; echo '```'; grep -E '^\s+# |^Plan:|No changes' "$2" | sed 's/\x1b\[[0-9;]*m//g' | head -150; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
}

log "Azure stack ($MODE)"
tf_init_azure "$AZ_DIR" "stack-azure-$MODE.tfstate"
terraform -chdir="$AZ_DIR" plan -input=false -no-color "${AZ_VARS[@]}" | tee "$STATE_DIR/plan-azure.txt"
summary "Azure stack ($MODE)" "$STATE_DIR/plan-azure.txt"
if [ "$MODE" = "showcase" ]; then
  need aws
  log "AWS stack ($MODE)"
  tf_init_aws "$AWS_DIR" "stack-aws-$MODE.tfstate"
  terraform -chdir="$AWS_DIR" plan -input=false -no-color "${AWS_VARS[@]}" | tee "$STATE_DIR/plan-aws.txt"
  summary "AWS stack ($MODE)" "$STATE_DIR/plan-aws.txt"
fi
log "plan only — nothing was created. Create with: make up MODE=$MODE (or the Forge workflow, action up)"
