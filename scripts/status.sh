#!/usr/bin/env bash
# What is running right now, and what is it costing?
source "$(dirname "$0")/lib.sh"
for m in lab showcase; do
  RGS=$(az group list --query "[?starts_with(name, 'rg-forge-$m-')].name" -o tsv | tr '\n' ' ')
  EKS=$(aws eks list-clusters --query "clusters[?@=='forge-$m']" --output text 2>/dev/null || true)
  if [ -n "$RGS$EKS" ]; then
    START_FILE="$STATE_DIR/session-start-$m"
    AGE=$([ -f "$START_FILE" ] && elapsed "$(cat "$START_FILE")" || echo "unknown")
    printf '%-9s RUNNING for %s  azure: %s %s\n' "$m" "$AGE" "$RGS" "${EKS:+ aws: $EKS}"
  else
    printf '%-9s off\n' "$m"
  fi
done
