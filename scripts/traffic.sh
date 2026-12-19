#!/usr/bin/env bash
# Point Azure Traffic Manager at the ingress of every apps cluster:
#   priority 1 Azure apps (Central India) → 2 AWS EKS (Mumbai) → 3 Azure DR (Hyderabad)
source "$(dirname "$0")/lib.sh"
MODE="${1:?mode}"
AZ_OUT="$(cat "$STATE_DIR/azure-outputs.json")"
TM=$(jq -r .traffic_manager_name.value <<<"$AZ_OUT")
RG=$(jq -r .platform.value.resource_group <<<"$AZ_OUT")
[ "$TM" != "null" ] || exit 0

endpoint() { # name priority target
  [ -n "$3" ] || { warn "no ingress address yet for $1 — re-run: scripts/traffic.sh $MODE"; return; }
  az network traffic-manager endpoint create -g "$RG" --profile-name "$TM" -n "$1" \
    --type externalEndpoints --target "$3" --priority "$2" --endpoint-status Enabled --output none
  log "traffic manager: $1 (priority $2) → $3"
}

ingress_of() { # kubeconfig-file namespace service
  KUBECONFIG="$1" kubectl -n "$2" get svc "$3" -o jsonpath='{.status.loadBalancer.ingress[0].ip}{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true
}

kc_aks() { # rg name file
  az aks get-credentials -g "$1" -n "$2" --file "$3" --overwrite-existing >/dev/null
  kubelogin convert-kubeconfig -l azurecli --kubeconfig "$3"
}

kc_aks "$(jq -r .apps.value.resource_group <<<"$AZ_OUT")" "$(jq -r .apps.value.name <<<"$AZ_OUT")" "$STATE_DIR/kc-apps"
endpoint azure-apps 1 "$(ingress_of "$STATE_DIR/kc-apps" aks-istio-ingress aks-istio-ingressgateway-external)"

EKS_NAME=$(jq -r .cluster_name.value "$STATE_DIR/aws-outputs.json")
aws eks update-kubeconfig --name "$EKS_NAME" --kubeconfig "$STATE_DIR/kc-eks" >/dev/null
endpoint aws-apps 2 "$(ingress_of "$STATE_DIR/kc-eks" istio-ingress istio-ingress)"

if [ "$(jq -r .dr.value <<<"$AZ_OUT")" != "null" ]; then
  kc_aks "$(jq -r .dr.value.resource_group <<<"$AZ_OUT")" "$(jq -r .dr.value.name <<<"$AZ_OUT")" "$STATE_DIR/kc-dr"
  endpoint azure-dr 3 "$(ingress_of "$STATE_DIR/kc-dr" aks-istio-ingress aks-istio-ingressgateway-external)"
fi
