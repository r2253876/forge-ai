#!/usr/bin/env bash
# One-time: write your GitHub repository into the GitOps files (Argo CD reads them from Git).
#   YOUR-USER/forge-ai  -> owner/repo          (repo URLs, catalog, image-signing subject)
#   ghcr.io/YOUR-USER   -> ghcr.io/<owner, lower case>  (container registry names are lower case)
#   YOUR-USER           -> owner               (tenant repo allow-list in projects.yaml)
source "$(dirname "$0")/lib.sh"
[[ "$GITHUB_REPO" == */* && "$GITHUB_REPO" != your-user/* ]] || die "set GITHUB_REPO=\"owner/repo\" in forge.env"
OWNER="${GITHUB_REPO%%/*}"; OWNER_LC="$(tr '[:upper:]' '[:lower:]' <<<"$OWNER")"
FILES=$(grep -rl "YOUR-USER" "$ROOT/gitops" "$ROOT/catalog" || true)
[ -n "$FILES" ] || { log "nothing to change — already pointing at your repo"; exit 0; }
# shellcheck disable=SC2086
sed -i -e "s#YOUR-USER/forge-ai#${GITHUB_REPO}#g" -e "s#ghcr.io/YOUR-USER#ghcr.io/${OWNER_LC}#g" -e "s#YOUR-USER#${OWNER}#g" $FILES
log "GitOps files now point at https://github.com/${GITHUB_REPO} — commit and push them."
