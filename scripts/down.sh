#!/usr/bin/env bash
# Delete a Forge AI environment completely — in the order that leaves nothing billing.
#   1. stop Argo CD from re-creating things (it would undo the deletes below)
#   2. delete Crossplane resources (databases, buckets) and wait until the clouds confirm
#   3. delete Kubernetes load balancers and volumes (AWS bills for these outside Terraform)
#   4. terraform destroy: federation → AWS and Azure in parallel
#   5. sweep both clouds for anything still tagged forge-env=<mode>, then report the session cost
source "$(dirname "$0")/lib.sh"
need terraform az aws kubectl jq
MODE="${1:-$FORGE_MODE}"
START=$(date +%s)
LOGDIR="$STATE_DIR/logs"; mkdir -p "$LOGDIR"
AZ_DIR="$ROOT/infra/stacks/azure"; AWS_DIR="$ROOT/infra/stacks/aws"; FED_DIR="$ROOT/infra/stacks/federation"
az account set --subscription "$AZ_SUBSCRIPTION_ID"

# A CI run (nightly teardown) comes from a runner IP the cluster APIs do not know yet.
# If kubectl cannot reach the API, add the runner IP first — otherwise Kubernetes-created
# load balancers and Crossplane resources would be left for the sweep to find.
reachable() { kubectl version --request-timeout=8s >/dev/null 2>&1; }
open_aks_api() { # rg name
  [ -n "${CI_RUNNER_IP:-}" ] && ! reachable || return 0
  local cur; cur=$(az aks show -g "$1" -n "$2" --query 'apiServerAccessProfile.authorizedIpRanges' -o tsv | paste -sd, -)
  log "adding runner $CI_RUNNER_IP to the API allow-list of $2 (1-3 min)"
  az aks update -g "$1" -n "$2" --api-server-authorized-ip-ranges "${cur:+$cur,}$CI_RUNNER_IP/32" --output none \
    || warn "could not open $2 to the runner"
}
open_eks_api() { # name
  [ -n "${CI_RUNNER_IP:-}" ] && ! reachable || return 0
  local cur; cur=$(aws eks describe-cluster --name "$1" --query 'cluster.resourcesVpcConfig.publicAccessCidrs' --output text | tr '\t' ',')
  log "adding runner $CI_RUNNER_IP to the API allow-list of $1 (2-5 min)"
  aws eks update-cluster-config --name "$1" --resources-vpc-config "publicAccessCidrs=${cur:+$cur,}$CI_RUNNER_IP/32" >/dev/null \
    && aws eks wait cluster-active --name "$1" || warn "could not open $1 to the runner"
}

tf_init_azure "$AZ_DIR" "stack-azure-$MODE.tfstate"
AZ_OUT="$(terraform -chdir="$AZ_DIR" output -json 2>/dev/null || echo '{}')"
PLATFORM_RG=$(jq -r '.platform.value.resource_group // empty' <<<"$AZ_OUT")
PLATFORM_AKS=$(jq -r '.platform.value.name // empty' <<<"$AZ_OUT")

if [ -n "$PLATFORM_AKS" ] && az aks show -g "$PLATFORM_RG" -n "$PLATFORM_AKS" >/dev/null 2>&1; then
  export KUBECONFIG="$STATE_DIR/kubeconfig"
  az aks get-credentials -g "$PLATFORM_RG" -n "$PLATFORM_AKS" --file "$KUBECONFIG" --overwrite-existing >/dev/null
  kubelogin convert-kubeconfig -l azurecli --kubeconfig "$KUBECONFIG"
  open_aks_api "$PLATFORM_RG" "$PLATFORM_AKS"

  log "1/5 pausing Argo CD"
  kubectl -n argocd scale statefulset argocd-application-controller --replicas=0 >/dev/null 2>&1 || true
  kubectl -n argocd scale deploy argocd-applicationset-controller --replicas=0 >/dev/null 2>&1 || true

  log "2/5 deleting Crossplane-managed cloud resources"
  for kind in $(kubectl api-resources --api-group=forge.io -o name 2>/dev/null); do
    kubectl delete "$kind" --all -A --wait=false >/dev/null 2>&1 || true
  done
  for _ in $(seq 1 60); do   # up to 15 minutes; databases take a while to delete
    # No Crossplane providers installed = no 'managed' resource type: that means nothing to wait for.
    LEFT=$( { kubectl get managed -o name 2>/dev/null || true; } | wc -l | tr -d ' ')
    [ "$LEFT" = "0" ] && break
    echo "   waiting for $LEFT cloud resources to be deleted..."; sleep 15
  done
  [ "${LEFT:-0}" = "0" ] || warn "$LEFT Crossplane resources still exist — the sweep below will catch them"
else
  warn "platform cluster not found — skipping Kubernetes clean-up (the sweep still runs)"
fi

# Pathwright self-service resources (storage, PostgreSQL) are deleted first, so the database is
# out of its delegated subnet before Terraform removes the network.
CP_RG="rg-forge-$MODE-crossplane"
if az group show -n "$CP_RG" >/dev/null 2>&1; then
  PW_IDS=$(az resource list -g "$CP_RG" --tag pathwright=true --query "[].id" -o tsv 2>/dev/null || true)
  if [ -n "$PW_IDS" ]; then
    log "   deleting $(wc -l <<<"$PW_IDS" | tr -d ' ') Pathwright self-service resources (databases take a few minutes)"
    # shellcheck disable=SC2086  # one id per word
    az resource delete --ids $PW_IDS >/dev/null || warn "some Pathwright resources were not deleted — the sweep below will catch them"
  fi
fi

# Pathwright self-service resources on AWS (lab), then the role that created them.
if [ "$MODE" = "lab" ]; then
  log "   deleting Pathwright AWS resources (EC2, RDS, DynamoDB, S3)"
  EC2_IDS=$(aws ec2 describe-instances --filters Name=tag:pathwright,Values=true \
    Name=instance-state-name,Values=pending,running,stopping,stopped \
    --query 'Reservations[].Instances[].InstanceId' --output text 2>/dev/null || true)
  # shellcheck disable=SC2086  # one id per word
  [ -z "$EC2_IDS" ] || aws ec2 terminate-instances --instance-ids $EC2_IDS >/dev/null || warn "EC2: terminate failed"
  for db in $(aws rds describe-db-instances --query "DBInstances[?starts_with(DBInstanceIdentifier,'pw-')].DBInstanceIdentifier" --output text 2>/dev/null); do
    aws rds delete-db-instance --db-instance-identifier "$db" --skip-final-snapshot --delete-automated-backups >/dev/null || warn "RDS: $db not deleted"
  done
  for t in $(aws dynamodb list-tables --query "TableNames[?starts_with(@,'pw-')]" --output text 2>/dev/null); do
    aws dynamodb delete-table --table-name "$t" >/dev/null || warn "DynamoDB: $t not deleted"
  done
  for b in $(aws s3api list-buckets --query "Buckets[?starts_with(Name,'pw-')].Name" --output text 2>/dev/null); do
    aws s3 rb "s3://$b" --force >/dev/null || warn "S3: $b not deleted (versioned objects? empty it in the console)"
  done
  SS_DIR="$ROOT/infra/stacks/aws-selfservice"
  tf_init_aws "$SS_DIR" "stack-aws-selfservice-$MODE.tfstate"
  terraform -chdir="$SS_DIR" destroy -auto-approve -input=false -no-color -var "mode=$MODE" -var "region=$AWS_REGION" \
    -var "owner_email=$OWNER_EMAIL" -var "platform_oidc_issuer=https://unused" \
    >"$LOGDIR/aws-selfservice-destroy.log" 2>&1 || warn "AWS self-service role destroy reported errors (see log)"
fi

log "3/5 deleting Kubernetes load balancers and volumes on EKS"
if [ "$MODE" = "showcase" ]; then
  EKS_NAME="forge-$MODE"   # fixed name, so this also works from a fresh CI runner
  if aws eks describe-cluster --name "$EKS_NAME" >/dev/null 2>&1; then
    aws eks update-kubeconfig --name "$EKS_NAME" --kubeconfig "$STATE_DIR/kc-eks" >/dev/null
    export KUBECONFIG="$STATE_DIR/kc-eks"
    open_eks_api "$EKS_NAME"
    kubectl get svc -A -o json | jq -r '.items[] | select(.spec.type=="LoadBalancer") | "\(.metadata.namespace) \(.metadata.name)"' \
      | while read -r ns name; do kubectl -n "$ns" delete svc "$name" --wait=true >/dev/null || true; done
    kubectl delete ingress --all -A --wait=true >/dev/null 2>&1 || true
    kubectl delete pvc --all -A --wait=false >/dev/null 2>&1 || true
    sleep 60   # give the AWS controllers time to remove the load balancers and volumes
  fi
fi

log "4/5 terraform destroy"
AZ_VARS=(-var "mode=$MODE" -var "istio_revision=unused-on-destroy" -var "location=$AZ_LOCATION"
         -var "dr_location=$AZ_DR_LOCATION" -var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP"
         -var "tf_state_storage_account=$TF_STATE_SA")
AWS_VARS=(-var "mode=$MODE" -var "region=$AWS_REGION" -var "owner_email=$OWNER_EMAIL" -var "admin_ip=$ADMIN_IP")
if [ "$MODE" = "showcase" ]; then
  tf_init_aws "$FED_DIR" "stack-federation-$MODE.tfstate"
  terraform -chdir="$FED_DIR" destroy -auto-approve -input=false -var "mode=$MODE" -var "region=$AWS_REGION" \
    -var "owner_email=$OWNER_EMAIL" -var "platform_oidc_issuer=https://unused" -var "eks_cluster_name=unused" \
    >"$LOGDIR/federation-destroy.log" 2>&1 || warn "federation destroy reported errors (see log)"
  tf_init_aws "$AWS_DIR" "stack-aws-$MODE.tfstate"
  run_logged aws "$LOGDIR/aws-destroy.log" terraform -chdir="$AWS_DIR" destroy -auto-approve -input=false -no-color "${AWS_VARS[@]}" &
  AWS_PID=$!
fi
run_logged azure "$LOGDIR/azure-destroy.log" terraform -chdir="$AZ_DIR" destroy -auto-approve -input=false -no-color "${AZ_VARS[@]}" \
  || warn "Azure destroy reported errors (see $LOGDIR/azure-destroy.log)"
if [ -n "${AWS_PID:-}" ]; then wait "$AWS_PID" || warn "AWS destroy reported errors (see $LOGDIR/aws-destroy.log)"; fi

log "5/5 sweeping for leftovers"
bash "$ROOT/scripts/sweep.sh" "$MODE" --delete || true

if [ -f "$STATE_DIR/session-start-$MODE" ]; then
  S=$(cat "$STATE_DIR/session-start-$MODE"); HOURS=$(awk "BEGIN{printf \"%.1f\", ($(date +%s)-$S)/3600 + 0.5}")
  RATE=$([ "$MODE" = "lab" ] && echo 0.16 || echo 0.50)
  printf '\nSession: about %s hours (incl. start-up) × ~$%s/hour ≈ $%s estimated.\n' \
    "$HOURS" "$RATE" "$(awk "BEGIN{printf \"%.2f\", $HOURS*$RATE}")"
  rm -f "$STATE_DIR/session-start-$MODE"
fi
rm -f "$STATE_DIR"/kubeconfig "$STATE_DIR"/kc-* "$STATE_DIR"/*-outputs.json
log "done in $(elapsed "$START"). Only the base layer remains (~\$1-6/month)."
