#!/usr/bin/env bash
# Test through Traefik. Keep the token endpoint and internal APIs private.
set -euo pipefail
cd "$(dirname "$0")/.."
namespace=rsoi-lab5
export JWT_ISSUER=http://localhost:18090/realms/rsoi

case "${1:-}" in
  in-cluster)
    export SERVICE_URL=http://traefik.traefik.svc.cluster.local
    export KEYCLOAK_URL=http://keycloak:8080
    export RESERVATION_URL=http://reservation:8070 PAYMENT_URL=http://payment:8060 LOYALTY_URL=http://loyalty:8050
    ;;
  local|tunnel)
    : "${KUBECONFIG:?Set the dedicated KUBECONFIG for lab 5}"
    : "${KUBE_CONTEXT:?Set KUBE_CONTEXT for lab 5}"
    k=(kubectl --context "$KUBE_CONTEXT")
    logdir=$(mktemp -d)
    pids=()
    cleanup() {
      local pid
      for pid in "${pids[@]}"; do
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
      done
      rm -f "$logdir"/*.log
      rmdir "$logdir"
    }
    trap cleanup EXIT
    trap 'exit 1' INT TERM
    forward() {
      local ns=$1 service=$2 ports=$3 log="$logdir/$2.log"
      : > "$log"
      "${k[@]}" -n "$ns" port-forward --address 127.0.0.1 "svc/$service" "$ports" >"$log" 2>&1 &
      pids+=("$!")
    }
    forward traefik traefik 18080:80
    forward "$namespace" keycloak 18090:8080
    forward "$namespace" reservation 18070:8070
    forward "$namespace" payment 18060:8060
    forward "$namespace" loyalty 18050:8050
    for log in "$logdir"/*.log; do
      for _ in {1..60}; do
        if grep -q '^Forwarding from ' "$log"; then break; fi
        if grep -qiE 'error|unable|forbidden' "$log"; then break; fi
        sleep 1
      done
      grep -q '^Forwarding from ' "$log" || { cat "$log" >&2; exit 1; }
    done
    for pid in "${pids[@]}"; do
      kill -0 "$pid" 2>/dev/null || { cat "$logdir"/*.log >&2; exit 1; }
    done
    export SERVICE_URL=http://127.0.0.1:18080 KEYCLOAK_URL=http://127.0.0.1:18090
    export RESERVATION_URL=http://127.0.0.1:18070 PAYMENT_URL=http://127.0.0.1:18060 LOYALTY_URL=http://127.0.0.1:18050
    if [[ $1 == tunnel ]]; then
      echo "Gateway via Ingress $SERVICE_URL, Keycloak $KEYCLOAK_URL (Ctrl+C to stop)"
      wait "${pids[0]}"
      exit 0
    fi
    read_key() {
      "${k[@]}" -n "$namespace" get secret keycloak-credentials -o "jsonpath={.data.$1}" | openssl base64 -d -A
    }
    KEYCLOAK_TEST_PASSWORD=$(read_key KEYCLOAK_TEST_PASSWORD)
    KEYCLOAK_CLIENT_SECRET=$(read_key KEYCLOAK_CLIENT_SECRET)
    export KEYCLOAK_TEST_PASSWORD KEYCLOAK_CLIENT_SECRET
    ;;
  *) echo "Usage: bash k8s/test.sh local|tunnel|in-cluster" >&2; exit 2 ;;
esac
curl -fsS --retry 15 --retry-all-errors --retry-delay 2 --max-time 5 "$SERVICE_URL/manage/health" -o /dev/null
node keycloak/check-token.mjs --services
node v2/postman/run.cjs
