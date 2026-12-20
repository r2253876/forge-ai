#!/usr/bin/env bash
# Shared helpers for Forge AI scripts. Sourced, not executed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="$ROOT/.forge"
mkdir -p "$STATE_DIR"

if [ -f "$ROOT/forge.env" ]; then
  # shellcheck disable=SC1091
  source "$ROOT/forge.env"
else
  echo "forge.env not found. Copy forge.env.example to forge.env and fill it in." >&2
  exit 1
fi

# Derived names (stable, so every run finds the same state)
SUFFIX="$(printf '%s' "$AZ_SUBSCRIPTION_ID" | sha256sum | cut -c1-6)"
export TF_STATE_RG="rg-forge-tfstate"
export TF_STATE_SA="stforge${SUFFIX}"
export TF_STATE_BUCKET="forge-tfstate-${AWS_ACCOUNT_ID}-${AWS_REGION}"
export ARM_SUBSCRIPTION_ID="$AZ_SUBSCRIPTION_ID"
export ARM_TENANT_ID="$AZ_TENANT_ID"
export AWS_REGION
# Local runs use a named profile; CI gets credentials from OIDC (AWS_PROFILE empty).
if [ -n "${AWS_PROFILE:-}" ]; then export AWS_PROFILE; else unset AWS_PROFILE; fi
export TF_IN_AUTOMATION=1

log()  { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!!  %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31mxx  %s\033[0m\n' "$*" >&2; exit 1; }

need() { for c in "$@"; do command -v "$c" >/dev/null || die "missing tool: $c"; done; }

# Common -var flags for every stack
tf_common_vars() {
  printf -- '-var=owner_email=%s -var=admin_ip=%s ' "$OWNER_EMAIL" "$ADMIN_IP"
}

# terraform init for a stack with the Azure backend (Azure stacks) or S3 backend (AWS stacks)
tf_init_azure() { # dir key
  terraform -chdir="$1" init -input=false -upgrade=false \
    -backend-config="resource_group_name=$TF_STATE_RG" \
    -backend-config="storage_account_name=$TF_STATE_SA" \
    -backend-config="container_name=tfstate" \
    -backend-config="key=$2" >/dev/null
}
tf_init_aws() { # dir key
  terraform -chdir="$1" init -input=false -upgrade=false \
    -backend-config="bucket=$TF_STATE_BUCKET" \
    -backend-config="key=$2" \
    -backend-config="region=$AWS_REGION" >/dev/null
}

# JSON list of extra API CIDRs: the CI runner (CI_RUNNER_IP, set by the workflows) plus any IPs given.
ci_ips_json() {
  local ips=() ip
  for ip in ${CI_RUNNER_IP:-} "$@"; do [ -n "$ip" ] && ips+=("\"${ip%/32}/32\""); done
  local IFS=,; printf '[%s]' "${ips[*]}"
}

# Object id and type of whoever az is signed in as (a user locally, a service principal in CI).
# Read from the access token, so it needs no Microsoft Graph permissions.
az_me() {
  local tok payload
  tok=$(az account get-access-token --query accessToken -o tsv)
  payload=$(cut -d. -f2 <<<"$tok" | tr '_-' '/+'); while [ $(( ${#payload} % 4 )) -ne 0 ]; do payload="$payload="; done
  ME_ID=$(base64 -d <<<"$payload" 2>/dev/null | jq -r .oid)
  if [ "$(az account show --query user.type -o tsv)" = "servicePrincipal" ]; then ME_TYPE=ServicePrincipal; else ME_TYPE=User; fi
  export ME_ID ME_TYPE
}

# JSON list of availability zones from AZ_ZONES ("1,2,3" or empty = no zone pinning)
zones_json() {
  local z=() i
  IFS=, read -ra raw <<<"${AZ_ZONES:-}"
  for i in "${raw[@]}"; do i="${i// /}"; [ -n "$i" ] && z+=("\"$i\""); done
  local IFS=,; printf '[%s]' "${z[*]}"
}

# JSON list of extra cluster admins (AZ_ADMIN_OBJECT_ID, comma-separated object IDs)
admins_json() {
  local ids=() id
  IFS=, read -ra raw <<<"${AZ_ADMIN_OBJECT_ID:-}"
  for id in "${raw[@]}"; do id="${id// /}"; [ -n "$id" ] && ids+=("\"$id\""); done
  local IFS=,; printf '[%s]' "${ids[*]}"
}

# Run a command, show its output live with a prefix and keep a copy in a log file.
#   run_logged <prefix> <logfile> <command...>        (append with RUN_LOG_APPEND=1)
run_logged() {
  local prefix="$1" logfile="$2"; shift 2
  local mode=">"; [ "${RUN_LOG_APPEND:-0}" = "1" ] && mode=">>"
  if [ "$mode" = ">>" ]; then "$@" 2>&1 | tee -a "$logfile" | sed -u "s/^/[$prefix] /"
  else "$@" 2>&1 | tee "$logfile" | sed -u "s/^/[$prefix] /"; fi
  return "${PIPESTATUS[0]}"
}

elapsed() { local s=$(( $(date +%s) - $1 )); printf '%dm%02ds' $((s/60)) $((s%60)); }
