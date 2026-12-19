#!/usr/bin/env bash
# The default action is offline. Only "up" creates billable resources.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export KUBECONFIG="${LAB5_KUBECONFIG:-$HOME/.kube/rsoi-lab5.yaml}"
export KUBE_CONTEXT=yc-rsoi-lab5
case "${1:-}" in
  status|test|tunnel)
    if [[ -n ${LAB5_INTERFACE:-} ]]; then
      exec python3 k8s/mac-interface.py bash k8s/lab5.sh "$1"
    fi
    ;;
esac
services=(gateway reservation payment loyalty)
registry=registry.yandexcloud.net
inputs=(.dockerignore shared gateway-service payment-service loyalty-service reservation-service)
revision=$(git rev-list -1 HEAD -- "${inputs[@]}")

check() {
  local tool
  for tool in yc docker kubectl helm jq node npm python3 openssl curl; do
    command -v "$tool" >/dev/null || { echo "Не найден $tool" >&2; exit 1; }
  done
  node -e 'if (Number(process.versions.node.split(".")[0]) < 22) process.exit(1)'
  helm lint helm/postgres
  helm lint helm/keycloak --set-file realm=keycloak/rsoi-realm.json
  for service in "${services[@]}"; do
    helm lint helm/service -f "helm/values/$service.yaml"
  done
  echo "KUBECONFIG=$KUBECONFIG"
  echo "Версия приложений $revision"
}

prepare() {
  check
  if [[ -z "$revision" || -n $(git status --porcelain -- "${inputs[@]}") ]]; then
    echo 'Для публикации под тегом Git зафиксируйте изменения в исходниках сервисов.' >&2
    exit 1
  fi
  docker info >/dev/null
  npm ci --prefix v2/postman --ignore-scripts --no-audit --no-fund --prefer-offline
  for service in "${services[@]}"; do
    local_tag="rsoi-lab5-amd64:$service-$revision"
    if [[ $(docker image inspect "$local_tag" --format '{{.Os}}/{{.Architecture}}' 2>/dev/null || true) != linux/amd64 ]]; then
      docker build --platform linux/amd64 --load -t "$local_tag" -f "$service-service/Dockerfile" .
    fi
    docker run --rm --platform linux/amd64 --network none \
      -v "$PWD/$service-service/tests:/app/tests:ro" -e DB_HOST=localhost -e DB_PORT=5432 \
      -e DB_NAME=test -e DB_USER=test -e DB_PASS=test "$local_tag" python -B -m unittest discover -s tests
  done
}

select_registry() {
  [[ $1 =~ ^[a-z0-9]+$ ]] || { echo "Invalid registry ID" >&2; exit 1; }
  export IMAGE="$registry/$1/hotel" IMAGE_TAG="$revision"
}

publish() (
  # Only the push subprocess uses this short-lived config. Leave Docker Desktop's login intact.
  host=$(docker context inspect --format '{{(index .Endpoints "docker").Host}}')
  auth=$(mktemp -d)
  trap 'rm -f "$auth/config.json"; rmdir "$auth"' EXIT
  for attempt in 1 2 3; do
    if yc iam create-token | python3 -c '
import base64, json, sys
token = sys.stdin.read().strip()
if not token:
    sys.exit("yc did not return an IAM token")
auth = base64.b64encode(("iam:" + token).encode()).decode()
json.dump({"auths": {sys.argv[1]: {"auth": auth}}}, sys.stdout)
' "$registry" >"$auth/config.json"; then
      break
    fi
    [[ $attempt != 3 ]] || exit 1
    sleep "$((attempt * 2))"
  done
  for service in "${services[@]}"; do
    remote="$IMAGE:$service-$IMAGE_TAG"
    docker tag "rsoi-lab5-amd64:$service-$revision" "$remote"
    for attempt in 1 2 3; do
      if docker --host "$host" --config "$auth" push "$remote"; then
        break
      fi
      [[ $attempt != 3 ]] || exit 1
      sleep "$((attempt * 2))"
    done
  done
)

case "${1:-check}" in
  check) check ;;
  prepare) prepare ;;
  publish)
    select_registry "${REGISTRY_ID:?Set REGISTRY_ID to the lab 5 Cloud Registry ID}"
    prepare
    publish
    ;;
  up)
    prepare
    CLOUD_ID=${CLOUD_ID:-$(yc config get cloud-id)}
    if [[ -z ${ADMIN_CIDR:-} ]]; then
      address=$(curl -4fsS --max-time 10 https://api.ipify.org ||
                curl -4fsS --max-time 10 https://ipinfo.io/ip)
      ADMIN_CIDR="$address/32"
    fi
    export CLOUD_ID ADMIN_CIDR
    echo "Платный стенд rsoi-lab5. Облако $CLOUD_ID, доступ с $ADMIN_CIDR."
    echo 'Для создания или обновления стенда введите rsoi-lab5'
    read -r answer
    [[ "$answer" == rsoi-lab5 ]] || exit 1
    state=$(mktemp)
    trap 'rm -f "$state"' EXIT
    bash k8s/yandex.sh create | tee "$state"
    registry_id=$(sed -n 's/^REGISTRY_ID=//p' "$state")
    select_registry "$registry_id"
    publish
    bash k8s/deploy.sh infra
    bash k8s/deploy.sh apps
    bash k8s/test.sh local
    ip=$(kubectl --context "$KUBE_CONTEXT" -n traefik get service traefik \
      -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
    if [[ -n "$ip" ]] && curl -fsS --max-time 5 --retry 12 --retry-delay 5 --retry-all-errors \
        "http://$ip/manage/health" -o /dev/null; then
      echo "Внешний Ingress доступен http://$ip/manage/health"
    else
      echo "Не удалось проверить внешний IP Ingress. Проверьте адрес, ADMIN_CIDR и состояние балансировщика." >&2
      exit 1
    fi
    ;;
  test) bash k8s/test.sh local ;;
  tunnel) bash k8s/test.sh tunnel ;;
  status)
    kubectl --context "$KUBE_CONTEXT" -n rsoi-lab5 get deployments,statefulsets,pods,ingress,pvc
    kubectl --context "$KUBE_CONTEXT" -n traefik get service traefik
    ;;
  *) echo "Usage: bash k8s/lab5.sh check|prepare|publish|up|test|tunnel|status" >&2; exit 2 ;;
esac
