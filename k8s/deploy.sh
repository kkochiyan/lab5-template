#!/usr/bin/env bash
# Deploy only to the explicitly selected cluster. Infra uses Helm's default
# Secret storage. App releases use ConfigMaps so the CI role needs no Secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
namespace=rsoi-lab5
: "${KUBECONFIG:?Set the dedicated KUBECONFIG for lab 5}"
: "${KUBE_CONTEXT:?Set KUBE_CONTEXT for lab 5}"
if [[ $(kubectl config current-context) != "$KUBE_CONTEXT" ]]; then
  echo "Unexpected kubectl context. Expected $KUBE_CONTEXT" >&2
  exit 1
fi
unset HELM_DRIVER HELM_KUBECONTEXT
k=(kubectl --context "$KUBE_CONTEXT" -n "$namespace")
issuer_base=http://localhost:18090

install_infrastructure() {
  if [[ -z $(kubectl get namespace "$namespace" --ignore-not-found -o name) ]]; then
    kubectl create namespace "$namespace"
  fi
  bash helm/postgres/create-secrets.sh "$namespace"
  if [[ -z $("${k[@]}" get secret keycloak-credentials --ignore-not-found -o name) ]]; then
    for key in KEYCLOAK_ADMIN_PASSWORD KEYCLOAK_TEST_PASSWORD KEYCLOAK_CLIENT_SECRET; do
      value=$(openssl rand -hex 24)
      printf '%s=%s\n' "$key" "$value"
    done | "${k[@]}" create secret generic keycloak-credentials --from-env-file=/dev/stdin
  fi

  helm upgrade --install postgres helm/postgres -n "$namespace" --wait --timeout 7m
  helm upgrade --install keycloak helm/keycloak -n "$namespace" --wait --timeout 7m \
    --set-file realm=keycloak/rsoi-realm.json --set-string hostname="$issuer_base"
  helm upgrade --install traefik traefik --repo https://traefik.github.io/charts \
    --version 43.2.0 -n traefik --create-namespace --wait --timeout 7m \
    --set ports.web.nodePort=30080 --set ports.websecure.expose.default=false \
    --set providers.kubernetesCRD.enabled=false --set providers.kubernetesIngress.enabled=true \
    --set 'providers.kubernetesIngress.namespaces[0]=rsoi-lab5' \
    --set 'providers.kubernetesIngress.namespaces[1]=traefik'
}

install_services() {
  : "${IMAGE:?Set IMAGE to the application image repository}"
  : "${IMAGE_TAG:?Set IMAGE_TAG to the build revision}"
  for service in payment loyalty reservation gateway; do
    HELM_DRIVER=configmap helm upgrade --install "$service" helm/service -n "$namespace" \
      -f "helm/values/$service.yaml" --set-string "image.repository=$IMAGE" \
      --set-string "image.tag=$service-$IMAGE_TAG" \
      --set-string "env.JWT_ISSUER=$issuer_base/realms/rsoi" --wait --timeout 5m
    "${k[@]}" rollout status "deployment/$service" --timeout=120s
  done
  "${k[@]}" get deployments,ingress
}

case "${1:-}" in
  infra) install_infrastructure ;;
  apps) install_services ;;
  *) echo "Usage: bash k8s/deploy.sh infra|apps" >&2; exit 2 ;;
esac
