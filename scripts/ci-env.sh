#!/usr/bin/env bash
# CI helper: write forge.env from the repository variables (passed as JSON in VARS_JSON).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${VARS_JSON:?VARS_JSON not set}"
KEYS=(AZ_SUBSCRIPTION_ID AZ_TENANT_ID AZ_LOCATION AZ_DR_LOCATION AZ_OPENAI_LOCATION AWS_ACCOUNT_ID AWS_REGION
      GITHUB_REPO OWNER_EMAIL ADMIN_IP AZURE_BUDGET AWS_BUDGET FORGE_MODE
      AZ_NODE_SIZE AZ_SPOT_SIZE LAB_SPOT_POOL AZ_MONITORING AZ_OPENAI_ENABLED FORGE_MAX_HOURS
      AWS_GH_OIDC_PROVIDER_ARN)
: > "$ROOT/forge.env"
for k in "${KEYS[@]}"; do
  v="$(jq -r --arg k "$k" '.[$k] // empty' <<<"$VARS_JSON")"
  [ -n "$v" ] && printf '%s="%s"\n' "$k" "$v" >> "$ROOT/forge.env"
done
# In CI the credentials come from OIDC, not from a named profile.
echo 'AWS_PROFILE=""' >> "$ROOT/forge.env"
[ -n "$(grep GITHUB_REPO= "$ROOT/forge.env" | cut -d'"' -f2)" ] || sed -i "s#^GITHUB_REPO=.*#GITHUB_REPO=\"${GITHUB_REPOSITORY}\"#" "$ROOT/forge.env"
