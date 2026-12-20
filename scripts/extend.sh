#!/usr/bin/env bash
# Give a running session more time before the Session timer deletes it.
#   scripts/extend.sh <mode> <extra-hours>
source "$(dirname "$0")/lib.sh"
MODE="${1:?mode}"; EXTRA="${2:?hours}"
RG="rg-forge-$MODE-platform"
az group show -n "$RG" >/dev/null 2>&1 || die "$MODE is not running"
STARTED=$(az group show -n "$RG" --query 'tags."forge-started"' -o tsv)
MAX=$(az group show -n "$RG" --query 'tags."forge-max-hours"' -o tsv)
[ -n "$STARTED" ] || STARTED=$(date -u +%s)
NEW=$(( ${MAX:-4} + EXTRA ))
az group update -n "$RG" --output none --set "tags.forge-started=$STARTED" "tags.forge-max-hours=$NEW"
LEFT=$(( (STARTED + NEW*3600 - $(date -u +%s)) / 60 ))
log "$MODE will be deleted automatically in about $((LEFT/60))h$((LEFT%60))m (limit now $NEW h)"
