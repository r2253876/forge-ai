#!/usr/bin/env bash
# Install Argo CD on the platform cluster and register every cluster with it.
# Cluster connections use Workload Identity (Azure) and web-identity federation (AWS):
# no kubeconfigs, passwords or access keys are stored anywhere.
source "$(dirname "$0")/lib.sh"
MODE="${1:?mode}"
export KUBECONFIG="$STATE_DIR/kubeconfig"
AZ_OUT="$(cat "$STATE_DIR/azure-outputs.json")"
ARGOCD_CHART_VERSION="10.20.4"   # Argo CD v3.6 — keep in step with gitops/platform/argocd.yaml
REPO_URL="https://github.com/${GITHUB_REPO}.git"
TENANT=$(jq -r .tenant_id.value <<<"$AZ_OUT")
ARGO_ID=$(jq -r .identities.value.argocd <<<"$AZ_OUT")
GEN="$STATE_DIR/argocd-generated-values.yaml"

# ---- Argo CD values that depend on this run ----
{
  echo "global:"
  echo "  podLabels: { azure.workload.identity/use: \"true\" }"
  for c in controller server applicationSet; do
    echo "$c:"
    echo "  serviceAccount:"
    echo "    annotations: { azure.workload.identity/client-id: \"$ARGO_ID\" }"
    if [ "$MODE" = "showcase" ] && [ "$c" != "applicationSet" ]; then   # only these two talk to clusters
      ROLE=$(jq -r .role_arns.value.argocd "$STATE_DIR/federation-outputs.json")
      cat <<YAML
  env:
    - { name: AWS_ROLE_ARN, value: "$ROLE" }
    - { name: AWS_WEB_IDENTITY_TOKEN_FILE, value: /var/run/secrets/aws/token }
    - { name: AWS_REGION, value: "$AWS_REGION" }
  volumes:
    - name: aws-token
      projected:
        sources:
          - serviceAccountToken: { audience: sts.amazonaws.com, expirationSeconds: 3600, path: token }
  volumeMounts:
    - { name: aws-token, mountPath: /var/run/secrets/aws, readOnly: true }
YAML
    fi
  done
} > "$GEN"

log "installing Argo CD (chart $ARGOCD_CHART_VERSION)"
helm repo add argo https://argoproj.github.io/argo-helm >/dev/null 2>&1 || true
helm repo update argo >/dev/null
helm upgrade --install argocd argo/argo-cd --version "$ARGOCD_CHART_VERSION" \
  -n argocd --create-namespace --wait --timeout 10m \
  -f "$ROOT/gitops/bootstrap/argocd-values.yaml" -f "$GEN" >/dev/null

# Private repo: Argo CD needs a read token (FORGE_REPO_TOKEN, a fine-grained PAT with
# Contents: read-only on this repo). A public repo needs nothing.
if [ -n "${FORGE_REPO_TOKEN:-}" ]; then
  log "adding read access to the private repo"
  kubectl -n argocd create secret generic repo-forge --dry-run=client -o yaml \
    --from-literal=type=git --from-literal=url="$REPO_URL" \
    --from-literal=username=git --from-literal=password="$FORGE_REPO_TOKEN" \
    | kubectl label --local -f - argocd.argoproj.io/secret-type=repository -o yaml \
    | kubectl apply -f - >/dev/null
fi

# Common annotations: values ApplicationSets template into Helm charts per cluster.
annotations() {
  cat <<JSON
"forge.io/mode": "$MODE",
"forge.io/repo-url": "$REPO_URL",
"forge.io/tenant-id": "$TENANT",
"forge.io/subscription-id": "$AZ_SUBSCRIPTION_ID",
"forge.io/admin-ip": "$ADMIN_IP",
"forge.io/ai-gateway-client-id": "$(jq -r '.identities.value["ai-gateway"]' <<<"$AZ_OUT")",
"forge.io/backstage-client-id": "$(jq -r .identities.value.backstage <<<"$AZ_OUT")",
"forge.io/crossplane-client-id": "$(jq -r .identities.value.crossplane <<<"$AZ_OUT")",
"forge.io/crossplane-rg": "$(jq -r .crossplane.value.resource_group <<<"$AZ_OUT")",
"forge.io/postgres-subnet-id": "$(jq -r .crossplane.value.postgres_subnet_id <<<"$AZ_OUT")",
"forge.io/postgres-dns-zone": "$(jq -r .crossplane.value.postgres_dns_zone <<<"$AZ_OUT")",
"forge.io/openai-endpoint": "$(jq -r '.openai.value.endpoint // ""' <<<"$AZ_OUT")",
"forge.io/openai-deployment": "$(jq -r '.openai.value.deployment // ""' <<<"$AZ_OUT")",
"forge.io/key-vault": "$(jq -r .key_vault_name.value <<<"$AZ_OUT")",
"forge.io/aws-region": "$AWS_REGION",
"forge.io/aws-pathwright-role": "$( [ -f "$STATE_DIR/aws-selfservice-outputs.json" ] && jq -r '.role_arn.value // ""' "$STATE_DIR/aws-selfservice-outputs.json" || echo "" )",
"forge.io/aws-crossplane-role": "$( [ "$MODE" = "showcase" ] && jq -r .role_arns.value.crossplane "$STATE_DIR/federation-outputs.json" || echo "" )"
JSON
}

cluster_secret() { # name server labels-json config-json
  kubectl apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Secret
metadata:
  name: cluster-$1
  namespace: argocd
  labels: $(jq -c '. + {"argocd.argoproj.io/secret-type":"cluster"}' <<<"$3")
  annotations: { $(annotations) }
type: Opaque
stringData:
  name: "$1"
  server: "$2"
  config: '$4'
YAML
}

aks_ca() { # rg name
  local tmp; tmp="$(mktemp)"
  az aks get-credentials -g "$1" -n "$2" --file "$tmp" --overwrite-existing >/dev/null
  kubectl config view --raw --kubeconfig "$tmp" -o jsonpath='{.clusters[0].cluster.certificate-authority-data}'
  rm -f "$tmp"
}

aks_config() { # ca
  jq -cn --arg ca "$1" --arg id "$ARGO_ID" --arg t "$TENANT" '{
    execProviderConfig: { command: "argocd-k8s-auth", args: ["azure"], apiVersion: "client.authentication.k8s.io/v1beta1",
      env: { AAD_LOGIN_METHOD: "workloadidentity", AAD_ENVIRONMENT_NAME: "AzurePublicCloud",
             AZURE_CLIENT_ID: $id, AZURE_TENANT_ID: $t,
             AZURE_FEDERATED_TOKEN_FILE: "/var/run/secrets/azure/tokens/azure-identity-token",
             AZURE_AUTHORITY_HOST: "https://login.microsoftonline.com/" } },
    tlsClientConfig: { insecure: false, caData: $ca } }'
}

# Platform cluster registers itself (in lab mode it also runs the apps).
APPS_LABEL=$([ "$MODE" = "lab" ] && echo '"true"' || echo '"false"')
# AI gateway runs where apps run (its identity trusts the apps cluster) — only if the base layer has OpenAI
HAS_AI=$([ -n "$(jq -r '.openai.value.endpoint // ""' <<<"$AZ_OUT")" ] && echo true || echo false)
PLATFORM_AI=$([ "$MODE" = "lab" ] && echo "\"$HAS_AI\"" || echo '"false"')
cluster_secret platform "https://kubernetes.default.svc" \
  "{\"forge.io/platform\":\"true\",\"forge.io/apps\":$APPS_LABEL,\"forge.io/ai\":$PLATFORM_AI,\"forge.io/cloud\":\"azure\"}" \
  '{"tlsClientConfig":{"insecure":false}}'

if [ "$MODE" = "showcase" ]; then
  APPS_RG=$(jq -r .apps.value.resource_group <<<"$AZ_OUT"); APPS_AKS=$(jq -r .apps.value.name <<<"$AZ_OUT")
  log "registering $APPS_AKS"
  cluster_secret azure-apps "https://$(jq -r .apps.value.fqdn <<<"$AZ_OUT"):443" \
    "{\"forge.io/apps\":\"true\",\"forge.io/ai\":\"$HAS_AI\",\"forge.io/cloud\":\"azure\"}" "$(aks_config "$(aks_ca "$APPS_RG" "$APPS_AKS")")"

  if [ "$(jq -r .dr.value <<<"$AZ_OUT")" != "null" ]; then
    DR_RG=$(jq -r .dr.value.resource_group <<<"$AZ_OUT"); DR_AKS=$(jq -r .dr.value.name <<<"$AZ_OUT")
    log "registering $DR_AKS"
    cluster_secret azure-dr "https://$(jq -r .dr.value.fqdn <<<"$AZ_OUT"):443" \
      '{"forge.io/apps":"true","forge.io/dr":"true","forge.io/cloud":"azure"}' "$(aks_config "$(aks_ca "$DR_RG" "$DR_AKS")")"
  fi

  AWS_OUT="$(cat "$STATE_DIR/aws-outputs.json")"
  EKS_NAME=$(jq -r .cluster_name.value <<<"$AWS_OUT")
  EKS_CA=$(aws eks describe-cluster --name "$EKS_NAME" --query cluster.certificateAuthority.data --output text)
  log "registering EKS $EKS_NAME"
  cluster_secret aws-apps "$(jq -r .cluster_endpoint.value <<<"$AWS_OUT")" \
    '{"forge.io/apps":"true","forge.io/cloud":"aws"}' \
    "$(jq -cn --arg n "$EKS_NAME" --arg ca "$EKS_CA" '{awsAuthConfig:{clusterName:$n},tlsClientConfig:{insecure:false,caData:$ca}}')"
fi

log "handing over to GitOps (root application)"
sed "s#https://github.com/YOUR-USER/forge-ai.git#$REPO_URL#g" "$ROOT/gitops/bootstrap/root.yaml" | kubectl apply -f - >/dev/null
