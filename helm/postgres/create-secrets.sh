#!/usr/bin/env bash
set -euo pipefail

namespace=${1:?Usage: bash helm/postgres/create-secrets.sh NAMESPACE}
for secret in postgres-admin reservation-db payment-db loyalty-db; do
  existing=$(kubectl -n "$namespace" get secret "$secret" --ignore-not-found -o name)
  if [[ -z "$existing" ]]; then
    password=$(openssl rand -hex 32)
    printf '%s' "$password" |
      kubectl -n "$namespace" create secret generic "$secret" --from-file=password=/dev/stdin
    unset password
  fi
done
