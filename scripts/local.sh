#!/usr/bin/env bash
# Forge AI on your laptop — $0. A kind cluster runs the same GitOps platform as the cloud
# "lab" mode: Argo CD, Kyverno + Forge policies, Crossplane core, Backstage and the baseline
# (namespaces, quotas, health page). No cloud account is touched.
#   scripts/local.sh up | down | status
# Needs: Docker (Docker Desktop with WSL 2 on Windows, 6 GB+ memory for Docker), kind, kubectl, helm.
# Argo CD reads gitops/ from your GitHub repo (GITHUB_REPO in forge.env), branch FORGE_BRANCH (default main).
# Private repo? export FORGE_REPO_TOKEN=<fine-grained token, Contents: read-only> before `make local-up`.
source "$(dirname "$0")/lib.sh"
ACTION="${1:-up}"
CLUSTER="forge-local"
BRANCH="${FORGE_BRANCH:-main}"
REPO_URL="https://github.com/${GITHUB_REPO}.git"
ARGOCD_CHART_VERSION="10.20.4"   # keep in step with scripts/register-clusters.sh
export KUBECONFIG="$STATE_DIR/kubeconfig-local"

case "$ACTION" in
up)
  need docker kind kubectl helm
  docker info >/dev/null 2>&1 || die "Docker is not running"
  [[ "$GITHUB_REPO" != your-user/* ]] || die "set GITHUB_REPO in forge.env and push the repo first (make init-repo)"
  START=$(date +%s)
  if ! grep -qx "$CLUSTER" <<<"$(kind get clusters 2>/dev/null)"; then
    log "creating kind cluster $CLUSTER"
    kind create cluster --name "$CLUSTER" --kubeconfig "$KUBECONFIG" --wait 120s --config - <<'KIND'
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
    labels: { topology.kubernetes.io/zone: local-1 }
KIND
  else
    kind export kubeconfig --name "$CLUSTER" --kubeconfig "$KUBECONFIG" >/dev/null
  fi

  log "installing Argo CD (chart $ARGOCD_CHART_VERSION)"
  helm repo add argo https://argoproj.github.io/argo-helm >/dev/null 2>&1 || true
  helm repo update argo >/dev/null
  helm upgrade --install argocd argo/argo-cd --version "$ARGOCD_CHART_VERSION" \
    -n argocd --create-namespace --wait --timeout 10m \
    -f "$ROOT/gitops/bootstrap/argocd-values.yaml" >/dev/null

  REPO_TOKEN="${FORGE_REPO_TOKEN:-${GITHUB_TOKEN:-}}"
  if [ -n "$REPO_TOKEN" ]; then
    log "adding read access to the private repo"
    kubectl -n argocd create secret generic repo-forge --dry-run=client -o yaml \
      --from-literal=type=git --from-literal=url="$REPO_URL" \
      --from-literal=username=git --from-literal=password="$REPO_TOKEN" \
      | kubectl label --local -f - argocd.argoproj.io/secret-type=repository -o yaml \
      | kubectl apply -f - >/dev/null
  fi

  log "registering the local cluster (platform + apps, cloud=local)"
  kubectl apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Secret
metadata:
  name: cluster-local
  namespace: argocd
  labels:
    argocd.argoproj.io/secret-type: cluster
    forge.io/platform: "true"
    forge.io/apps: "true"
    forge.io/cloud: local
  annotations:
    forge.io/mode: local
    forge.io/repo-url: "$REPO_URL"
    forge.io/tenant-id: ""
    forge.io/ai-gateway-client-id: ""
type: Opaque
stringData:
  name: local
  server: https://kubernetes.default.svc
  config: '{"tlsClientConfig":{"insecure":false}}'
YAML

  log "handing over to GitOps (forge-root → gitops/platform on $BRANCH)"
  sed -e "s#https://github.com/YOUR-USER/forge-ai.git#$REPO_URL#g" \
      -e "s#targetRevision: main#targetRevision: $BRANCH#" \
      "$ROOT/gitops/bootstrap/root.yaml" | kubectl apply -f - >/dev/null

  log "waiting for the platform apps (up to 10 min)"
  for _ in $(seq 1 40); do
    N=$(kubectl -n argocd get applications -o json 2>/dev/null \
      | jq '[.items[] | select(.status.health.status != "Healthy" or .status.sync.status != "Synced")] | length')
    T=$(kubectl -n argocd get applications --no-headers 2>/dev/null | wc -l | tr -d ' ')
    [ "${T:-0}" -ge 4 ] && [ "${N:-1}" = "0" ] && break
    sleep 15
  done
  kubectl -n argocd get applications -o custom-columns=APP:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status || true
  cat <<OUT

Forge AI (local) is up in $(elapsed "$START").   Cost: \$0.
  kubectl:     export KUBECONFIG=$KUBECONFIG
  Argo CD:     kubectl -n argocd port-forward svc/argocd-server 8080:443   →  https://localhost:8080  (user admin)
               password: kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
  Backstage:   kubectl -n backstage port-forward svc/backstage 7007:7007     →  http://localhost:7007
  Health page: kubectl -n forge-system port-forward svc/forge-home 8081:80   →  http://localhost:8081
When you are done:  make local-down
OUT
  ;;
down)
  need kind
  kind delete cluster --name "$CLUSTER"
  rm -f "$KUBECONFIG"
  log "local cluster deleted"
  ;;
status)
  need kind kubectl
  if grep -qx "$CLUSTER" <<<"$(kind get clusters 2>/dev/null)"; then
    kind export kubeconfig --name "$CLUSTER" --kubeconfig "$KUBECONFIG" >/dev/null
    kubectl -n argocd get applications -o custom-columns=APP:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status
  else
    echo "local     off"
  fi
  ;;
*) die "usage: scripts/local.sh up|down|status" ;;
esac
