#!/usr/bin/env bash
# CI helper: write forge.env from the repository variables (passed as JSON in VARS_JSON).
# Only the values that are unique to you are required; everything else has a default
# here and can be overridden by adding a repository variable with the same name.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${VARS_JSON:?VARS_JSON not set}"

REQUIRED=(AZ_SUBSCRIPTION_ID AZ_TENANT_ID AWS_ACCOUNT_ID OWNER_EMAIL ADMIN_IP)
declare -A DEFAULTS=(
  [AZ_LOCATION]=centralindia      [AZ_DR_LOCATION]=indiasouthcentral  [AZ_OPENAI_LOCATION]=centralindia
  [AWS_REGION]=ap-south-1         [AZURE_BUDGET]=10                   [AWS_BUDGET]=5
  [FORGE_MODE]=lab                [AZ_NODE_SIZE]=Standard_D4as_v5     [AZ_SPOT_SIZE]=Standard_D4as_v5
  [LAB_SPOT_POOL]=false           [AZ_MONITORING]=false               [AZ_OPENAI_ENABLED]=false
  [FORGE_MAX_HOURS]=4              [AZ_ADMIN_OBJECT_ID]=""
  [AZ_ZONES]=""
  [AZ_OPENAI_MODEL]=gpt-5-mini     [AZ_OPENAI_MODEL_VERSION]=2025-08-07
  [AZ_OPENAI_SKU]=GlobalStandard   [AZ_OPENAI_CAPACITY]=20
)
get() { jq -r --arg k "$1" '.[$k] // empty' <<<"$VARS_JSON"; }

: > "$ROOT/forge.env"
for k in "${REQUIRED[@]}"; do
  v="$(get "$k")"
  [ -n "$v" ] || { echo "::error::repository variable $k is missing (Settings → Secrets and variables → Actions → Variables)"; exit 1; }
  printf '%s="%s"\n' "$k" "$v" >> "$ROOT/forge.env"
done
for k in "${!DEFAULTS[@]}"; do
  v="$(get "$k" | tr -d '[:space:]')"
  case "${v,,}" in true|yes|on|1) [[ "${DEFAULTS[$k]}" =~ ^(true|false)$ ]] && v=true ;; false|no|off|0) [[ "${DEFAULTS[$k]}" =~ ^(true|false)$ ]] && v=false ;; esac
  printf '%s="%s"\n' "$k" "${v:-${DEFAULTS[$k]}}" >> "$ROOT/forge.env"
done

# Derived — no variables needed for these
ACCOUNT="$(get AWS_ACCOUNT_ID)"
printf 'GITHUB_REPO="%s"\n' "${GITHUB_REPOSITORY:?}" >> "$ROOT/forge.env"
printf 'AWS_GH_OIDC_PROVIDER_ARN="%s"\n' \
  "$(get AWS_GH_OIDC_PROVIDER_ARN || true)" >> "$ROOT/forge.env"
grep -q '^AWS_GH_OIDC_PROVIDER_ARN=""' "$ROOT/forge.env" && \
  sed -i "s#^AWS_GH_OIDC_PROVIDER_ARN=\"\"#AWS_GH_OIDC_PROVIDER_ARN=\"arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com\"#" "$ROOT/forge.env"
# GitHub's ID-based OIDC subject: repo:<owner>@<owner-id>/<repo>@<repo-id>
printf 'GH_OIDC_SUBJECT_PREFIX="repo:%s@%s/%s@%s"\n' "${GITHUB_REPOSITORY_OWNER:?}" "${GITHUB_REPOSITORY_OWNER_ID:?}" \
  "${GITHUB_REPOSITORY#*/}" "${GITHUB_REPOSITORY_ID:?}" >> "$ROOT/forge.env"
# In CI the credentials come from OIDC, not from a named profile.
echo 'AWS_PROFILE=""' >> "$ROOT/forge.env"
