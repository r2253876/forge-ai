#!/usr/bin/env bash
# Create a Forge AI environment in one run.
#   scripts/up.sh lab                 one AKS cluster                    ~ $0.16/hour
#   scripts/up.sh showcase            platform + apps AKS, EKS           ~ $0.50/hour
#   scripts/up.sh showcase --dr       ...plus the DR cluster in Hyderabad ~ $0.60/hour
source "$(dirname "$0")/lib.sh"
need terraform az aws kubectl helm jq kubelogin
MODE="${1:-$FORGE_MODE}"; shift || true
DR=false; [ "${1:-}" = "--dr" ] && DR=true
[ "$MODE" = "lab" ] || [ "$MODE" = "showcase" ] || die "mode must be lab or showcase"
START=$(date +%s)
LOGDIR="$STATE_DIR/logs"; mkdir -p "$LOGDIR"

az account set --subscription "$AZ_SUBSCRIPTION_ID"
ISTIO_REV="$(az aks mesh get-revisions -l "$AZ_LOCATION" --query 'meshRevisions[].revision' -o tsv | sort -V | tail -1)"
[ -n "$ISTIO_REV" ] || die "could not read Istio add-on revisions for $AZ_LOCATION"
log "mode=$MODE dr=$DR istio=$ISTIO_REV"

AZ_DIR="$ROOT/infra/stacks/azure"; AWS_DIR="$ROOT/infra/stacks/aws"; FED_DIR="$ROOT/infra/stacks/federation"
SS_DIR="$ROOT/infra/stacks/aws-selfservice"
AZ_VARS=(-var "mode=$MODE" -var "dr_enabled=$DR" -var "istio_revision=$ISTIO_REV"
         -var "location=$AZ_LOCATION" -var "dr_location=$AZ_DR_LOCATION"
         -var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP" -var "tf_state_storage_account=$TF_STATE_SA"
         -var "platform_vm_size=${AZ_NODE_SIZE:-Standard_D4as_v5}" -var "spot_vm_size=${AZ_SPOT_SIZE:-Standard_D4as_v5}"
         -var "lab_spot_pool=${LAB_SPOT_POOL:-true}" -var "monitoring_enabled=${AZ_MONITORING:-true}"
         -var "extra_api_ips=$(ci_ips_json)"
         -var "extra_cluster_admin_ids=$(admins_json)"
         -var "zones=$(zones_json)")
AWS_VARS=(-var "mode=$MODE" -var "region=$AWS_REGION" -var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP")

tf_init_azure "$AZ_DIR" "stack-azure-$MODE.tfstate"
[ "$MODE" = "showcase" ] && tf_init_aws "$AWS_DIR" "stack-aws-$MODE.tfstate"

# Show the price before paying it (optional: needs infracost + INFRACOST_API_KEY).
if command -v infracost >/dev/null && [ -n "${INFRACOST_API_KEY:-}" ]; then
  log "cost estimate"
  terraform -chdir="$AZ_DIR" plan -out "$STATE_DIR/az.tfplan" "${AZ_VARS[@]}" >/dev/null
  terraform -chdir="$AZ_DIR" show -json "$STATE_DIR/az.tfplan" > "$STATE_DIR/az.plan.json"
  infracost breakdown --path "$STATE_DIR/az.plan.json" --usage-file "$ROOT/infra/infracost-usage.yml" --format table || true
fi

# ---- 1. Clouds in parallel ----
log "creating Azure ($MODE) — log: $LOGDIR/azure.log"
run_logged azure "$LOGDIR/azure.log" terraform -chdir="$AZ_DIR" apply -auto-approve -input=false -no-color "${AZ_VARS[@]}" &
AZ_PID=$!
if [ "$MODE" = "showcase" ]; then
  log "creating AWS in parallel — log: $LOGDIR/aws.log"
  run_logged aws "$LOGDIR/aws.log" terraform -chdir="$AWS_DIR" apply -auto-approve -input=false -no-color "${AWS_VARS[@]}" -var "extra_api_cidrs=$(ci_ips_json)" &
  AWS_PID=$!
fi
wait $AZ_PID || { die "Azure apply failed (run 'make down' to clean up a partial run)"; }
log "Azure ready ($(elapsed "$START"))"
if [ "$MODE" = "showcase" ]; then
  wait "$AWS_PID" || { die "AWS apply failed (run 'make down' to clean up a partial run)"; }
  log "AWS ready ($(elapsed "$START"))"
fi

AZ_OUT="$(terraform -chdir="$AZ_DIR" output -json)"; echo "$AZ_OUT" > "$STATE_DIR/azure-outputs.json"
PLATFORM_RG=$(jq -r .platform.value.resource_group <<<"$AZ_OUT")
PLATFORM_AKS=$(jq -r .platform.value.name <<<"$AZ_OUT")
PLATFORM_IP=$(jq -r .platform.value.outbound_ip <<<"$AZ_OUT")

# ---- 2. Cross-cloud wiring (showcase) ----
if [ "$MODE" = "showcase" ]; then
  log "letting the Argo CD hub reach EKS (adds $PLATFORM_IP to the EKS API allow-list)"
  terraform -chdir="$AWS_DIR" apply -auto-approve -input=false "${AWS_VARS[@]}" \
    -var "extra_api_cidrs=$(ci_ips_json "$PLATFORM_IP")" >>"$LOGDIR/aws.log" 2>&1 || die "AWS second apply failed"
  AWS_OUT="$(terraform -chdir="$AWS_DIR" output -json)"; echo "$AWS_OUT" > "$STATE_DIR/aws-outputs.json"
  EKS_NAME=$(jq -r .cluster_name.value <<<"$AWS_OUT")
  log "federating AWS IAM with the AKS platform cluster (no AWS keys)"
  tf_init_aws "$FED_DIR" "stack-federation-$MODE.tfstate"
  terraform -chdir="$FED_DIR" apply -auto-approve -input=false -var "mode=$MODE" -var "region=$AWS_REGION" \
    -var "owner_email=$OWNER_EMAIL" -var "platform_oidc_issuer=$(jq -r .platform.value.oidc_issuer <<<"$AZ_OUT")" \
    -var "eks_cluster_name=$EKS_NAME" >"$LOGDIR/federation.log" 2>&1 || die "federation apply failed"
  terraform -chdir="$FED_DIR" output -json > "$STATE_DIR/federation-outputs.json"
fi

# ---- 2b. Pathwright self-service on AWS (lab): AWS trusts one AKS service account, no keys ----
if [ "$MODE" = "lab" ]; then
  log "letting Pathwright create AWS resources (web identity role, no keys)"
  tf_init_aws "$SS_DIR" "stack-aws-selfservice-$MODE.tfstate"
  run_logged aws "$LOGDIR/aws-selfservice.log" terraform -chdir="$SS_DIR" apply -auto-approve -input=false -no-color \
    -var "mode=$MODE" -var "region=$AWS_REGION" -var "owner_email=$OWNER_EMAIL" \
    -var "platform_oidc_issuer=$(jq -r .platform.value.oidc_issuer <<<"$AZ_OUT")" \
    && terraform -chdir="$SS_DIR" output -json > "$STATE_DIR/aws-selfservice-outputs.json" \
    || warn "AWS self-service role was not created — the site will show the AWS options as unavailable"
fi

# ---- 3. Argo CD on the platform cluster, then GitOps does the rest ----
export KUBECONFIG="$STATE_DIR/kubeconfig"
az aks get-credentials -g "$PLATFORM_RG" -n "$PLATFORM_AKS" --file "$KUBECONFIG" --overwrite-existing >/dev/null
kubelogin convert-kubeconfig -l azurecli --kubeconfig "$KUBECONFIG"
bash "$ROOT/scripts/register-clusters.sh" "$MODE"

log "waiting for platform apps to sync (up to 10 min)"
for _ in $(seq 1 40); do
  NOT_READY=$(kubectl -n argocd get applications -o json 2>/dev/null \
    | jq '[.items[] | select(.status.health.status != "Healthy" or .status.sync.status != "Synced")] | length')
  [ "${NOT_READY:-1}" = "0" ] && break
  sleep 15
done
kubectl -n argocd get applications -o custom-columns=APP:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status || true

[ "$MODE" = "showcase" ] && bash "$ROOT/scripts/traffic.sh" "$MODE" || true

date +%s > "$STATE_DIR/session-start-$MODE"
# Session timer: the hourly "Session timer" workflow deletes this environment once it is older
# than FORGE_MAX_HOURS (default 4). Extend a running session with:  make extend HOURS=2
az group update -n "$PLATFORM_RG" --output none \
  --set "tags.forge-started=$(date -u +%s)" "tags.forge-max-hours=${FORGE_MAX_HOURS:-4}" \
  || warn "could not set the session timer tags on $PLATFORM_RG"
RATE=$([ "$MODE" = "lab" ] && echo 0.16 || { $DR && echo 0.60 || echo 0.50; })
cat <<OUT

Forge AI ($MODE) is up in $(elapsed "$START").   Estimated cost: about \$$RATE/hour while it exists.
  kubectl:      export KUBECONFIG=$KUBECONFIG
  Argo CD:      kubectl -n argocd port-forward svc/argocd-server 8080:443   →  https://localhost:8080
                password: kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
  Backstage:    kubectl -n backstage port-forward svc/backstage 7007:7007     →  http://localhost:7007
$( [ "$MODE" = "showcase" ] && echo "  Global URL:   http://$(jq -r .traffic_manager_fqdn.value <<<"$AZ_OUT")" )
When you are done:  make down MODE=$MODE
Auto-delete:        after ${FORGE_MAX_HOURS:-4} h (Session timer workflow) — extend with: make extend HOURS=2
OUT
