#!/bin/bash
# Creates billable resources. Only the dedicated lab folder is managed.
set -euo pipefail
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 1 && ${1:-} == create ]] || fail 'Для создания платного стенда укажите bash k8s/yandex.sh create'
: "${CLOUD_ID:?Укажите CLOUD_ID целевого облака}"
: "${ADMIN_CIDR:?Укажите внешний IPv4 компьютера с маской /32}"
: "${KUBECONFIG:?Укажите отдельный абсолютный путь к kubeconfig для ЛР5}"
for tool in yc jq kubectl python3; do
    command -v "$tool" >/dev/null || fail "Не найден $tool"
done

# Reject invalid parameters before the first billable operation.
python3 - "$ADMIN_CIDR" "$KUBECONFIG" <<'PY'
import ipaddress
import sys
from pathlib import Path

try:
    ip = ipaddress.IPv4Address(sys.argv[1].removesuffix("/32"))
except ValueError:
    sys.exit("ADMIN_CIDR должен быть IPv4 с маской /32")
if sys.argv[1] != f"{ip}/32" or not ip.is_global or ip.is_multicast:
    sys.exit("ADMIN_CIDR должен содержать один публичный IPv4 с маской /32")
path = Path(sys.argv[2])
default = Path.home() / ".kube/config"
if (not path.is_absolute() or ":" in str(path) or path.is_symlink()
        or path.resolve() == default.resolve()
        or path.exists() and (not path.is_file() or default.exists() and path.samefile(default))):
    sys.exit("Нужен отдельный kubeconfig вне стандартного ~/.kube/config")
PY
config_dir=$(dirname "$KUBECONFIG")
mkdir -p "$config_dir"
[[ -w $config_dir && ( ! -e $KUBECONFIG || -w $KUBECONFIG ) ]] || fail 'Нет доступа к KUBECONFIG'

project=rsoi-lab5
context=yc-rsoi-lab5
zone=ru-central1-a
subnet=10.128.0.0/24
pods=10.96.0.0/16
services=10.112.0.0/16
folder_id=
yc_log=$(mktemp)
trap 'rm -f "$yc_log"' EXIT

# Do not read the previous lab's folder or change the active yc profile.
yc_json() {
    local attempt result
    local args=("$@" --cloud-id "$CLOUD_ID" --format json)
    if [[ $1 != resource-manager ]]; then
        args+=(--folder-id "${folder_id:?}")
    fi
    # Retry a read or a failed SDK startup. A timed-out write may have succeeded.
    for attempt in 1 2 3; do
        if result=$(yc "${args[@]}" 2>"$yc_log"); then
            printf '%s\n' "$result"
            return 0
        fi
        if [[ $attempt == 3 ]] || ! grep -Eq 'DeadlineExceeded|Unavailable|timeout|connection reset' "$yc_log" ||
            { [[ $3 != list && $3 != list-access-bindings ]] && ! grep -q 'failed to initialize SDK' "$yc_log"; }; then
            cat "$yc_log" >&2
            return 1
        fi
        echo "Ошибка соединения с Yandex Cloud. Повторяю $1 $2 $3" >&2
        sleep "$((attempt * 2))"
    done
}

# Some yc commands return no JSON for an empty list, others wrap the array.
# pipefail preserves any non-zero yc exit code, including permission errors.
yc_list() {
    local field=$1
    shift
    yc_json "$@" | jq -cse --arg field "$field" '
      if length == 0 then []
      elif length != 1 then error("Unexpected number of JSON documents")
      else .[0] | if type == "array" then .
        elif . == null or . == {} then []
        elif type == "object" and (.[$field] | type) == "array" then .[$field]
        else error("Invalid resource list") end
      end'
}

# A failed list must never be treated as an empty list. Select by exact name,
# then check the parent and ownership before using IDs or granting rights.
ensure_resource() {
    local service=$1 kind=$2 name=$3 parent_field=folder_id parent=$folder_id
    local marker=(--labels "project=$project")
    shift 3
    case "$kind" in
        folder) parent_field=cloud_id; parent=$CLOUD_ID ;;
        node-group) parent_field=cluster_id; parent=$cluster_id ;;
        registry) marker=(--description "Managed by $project") ;;
    esac
    resource=$(yc_list registries "$service" "$kind" list | jq -ce --arg name "$name" '
        map(select(.name == $name))
        | if length > 1 then error("Ambiguous resource name: " + $name) else .[0] // {} end')
    if [[ $resource == '{}' ]]; then
        printf 'Создаю %s %s\n' "$kind" "$name" >&2
        resource=$(yc_json "$service" "$kind" create --name "$name" "${marker[@]}" "$@")
    fi
    resource_id=$(jq -er --arg field "$parent_field" --arg parent "$parent" --arg project "$project" \
        --arg kind "$kind" --arg name "$name" '
        select(.name == $name and .[$field] == $parent)
        | select(if $kind == "registry" then .description == ("Managed by " + $project)
                 else .labels.project == $project end)
        | .id | select(type == "string" and length > 0)' <<<"$resource") ||
        fail "Не удалось подтвердить принадлежность ресурса $kind $name к $project"
}

ensure_role() {
    local service=$1 kind=$2 id=$3 role=$4 account=$5 granted
    granted=$(yc_list access_bindings "$service" "$kind" list-access-bindings --id "$id" |
        jq -r --arg role "$role" --arg account "$account" '
        if any(.[]; .subject.id == "allUsers" or .subject.id == "allAuthenticatedUsers")
          then error("Public access binding found") else . end
        | any(.[]; .role_id == $role and .subject.type == "serviceAccount" and .subject.id == $account)')
    [[ $granted == true || $granted == false ]] || fail "Не удалось проверить роль $role"
    if [[ $granted == false ]]; then
        yc_json "$service" "$kind" add-access-binding --id "$id" --role "$role" \
            --service-account-id "$account" >/dev/null
    fi
}

ensure_resource resource-manager folder "$project"
folder_id=$resource_id
jq -e '.status == "ACTIVE"' <<<"$resource" >/dev/null || fail 'Каталог не активен'
printf 'FOLDER_ID=%s\n' "$folder_id"

ensure_resource cloud-registry registry "$project" --registry-kind docker --registry-type local
registry_id=$resource_id
jq -e '.kind == "DOCKER" and .type == "LOCAL" and .status == "ACTIVE"' <<<"$resource" >/dev/null ||
    fail 'Нужен активный локальный реестр Docker'
printf 'REGISTRY_ID=%s\n' "$registry_id"

ensure_resource iam service-account "$project-cluster"
cluster_sa=$resource_id
ensure_resource iam service-account "$project-nodes"
node_sa=$resource_id
ensure_role resource-manager folder "$folder_id" k8s.clusters.agent "$cluster_sa"
ensure_role resource-manager folder "$folder_id" vpc.publicAdmin "$cluster_sa"
ensure_role resource-manager folder "$folder_id" load-balancer.admin "$cluster_sa"
ensure_role cloud-registry registry "$registry_id" cloud-registry.artifacts.puller "$node_sa"

ensure_resource vpc network "$project"
network_id=$resource_id
ensure_resource vpc subnet "$project-a" --network-id "$network_id" --zone "$zone" --range "$subnet"
subnet_id=$resource_id
jq -e --arg net "$network_id" --arg zone "$zone" --arg subnet "$subnet" \
    '.network_id == $net and .zone_id == $zone and .v4_cidr_blocks == [$subnet]' <<<"$resource" >/dev/null ||
    fail 'Подсеть отличается от ожидаемой конфигурации'

# Only these dedicated groups are managed. Replace the old /32 when the Mac changes networks.
ensure_group() {
    local name=$1
    shift
    ensure_resource vpc security-group "$name" --network-id "$network_id" "$@"
    jq -e --arg id "$network_id" '.network_id == $id' <<<"$resource" >/dev/null ||
        fail "Группа $name находится в другой сети"
    if [[ $name != "$project-internal" ]] && ! jq -e --arg cidr "$ADMIN_CIDR" '
        any(.rules[]; .description == "mac" and .cidr_blocks.v4_cidr_blocks == [$cidr])
        ' <<<"$resource" >/dev/null; then
        yc_json vpc security-group update --id "$resource_id" "$@" >/dev/null
    fi
}

# https://yandex.cloud/ru/docs/managed-kubernetes/operations/connect/security-groups
ensure_group "$project-internal" \
    --rule "direction=ingress,protocol=tcp,from-port=0,to-port=65535,predefined=loadbalancer_healthchecks" \
    --rule "direction=ingress,protocol=any,from-port=0,to-port=65535,predefined=self_security_group" \
    --rule "direction=egress,protocol=any,from-port=0,to-port=65535,predefined=self_security_group" \
    --rule "direction=ingress,protocol=icmp,v4-cidrs=[10.0.0.0/8,172.16.0.0/12,192.168.0.0/16]"
internal_sg=$resource_id
ensure_group "$project-api" \
    --rule "description=mac,direction=ingress,protocol=tcp,port=443,v4-cidrs=[$ADMIN_CIDR]" \
    --rule "direction=ingress,protocol=tcp,port=6443,v4-cidrs=[$ADMIN_CIDR]" \
    --rule "direction=ingress,protocol=tcp,port=443,v4-cidrs=[$pods]" \
    --rule "direction=ingress,protocol=tcp,port=6443,v4-cidrs=[$pods]" \
    --rule "direction=egress,protocol=any,from-port=0,to-port=65535,v4-cidrs=[$pods]" \
    --rule "direction=egress,protocol=udp,port=123,v4-cidrs=[0.0.0.0/0]"
api_sg=$resource_id
# Traefik ports.web.nodePort must be 30080. No SSH or other public NodePorts.
ensure_group "$project-workers" \
    --rule "description=mac,direction=ingress,protocol=tcp,port=30080,v4-cidrs=[$ADMIN_CIDR]" \
    --rule "direction=ingress,protocol=any,from-port=0,to-port=65535,v4-cidrs=[$pods,$services]" \
    --rule "direction=egress,protocol=any,from-port=0,to-port=65535,v4-cidrs=[0.0.0.0/0]"
worker_sg=$resource_id

ensure_resource managed-kubernetes cluster "$project" \
    --network-id "$network_id" --zone "$zone" --subnet-id "$subnet_id" --public-ip \
    --cluster-ipv4-range "$pods" --service-ipv4-range "$services" \
    --service-account-id "$cluster_sa" --node-service-account-id "$node_sa" \
    --security-group-ids "$internal_sg,$api_sg"
cluster_id=$resource_id
jq -e --arg network "$network_id" --arg sa "$cluster_sa" --arg nodes "$node_sa" \
    --arg internal "$internal_sg" --arg api "$api_sg" \
    '.status == "RUNNING" and .network_id == $network and .service_account_id == $sa
     and .node_service_account_id == $nodes
     and (.master.security_group_ids | sort) == ([$internal, $api] | sort)' <<<"$resource" >/dev/null ||
    fail 'Проверьте состояние, сеть, группы безопасности и аккаунты кластера перед повторным запуском'
printf 'CLUSTER_ID=%s\n' "$cluster_id"

ensure_resource managed-kubernetes node-group "$project-nodes" \
    --cluster-id "$cluster_id" --fixed-size 2 \
    --platform standard-v3 --cores 2 --memory 4 --disk-size 32 --disk-type network-hdd \
    --network-interface "subnets=$subnet_id,ipv4-address=nat,security-group-ids=[$internal_sg,$worker_sg]"
jq -e --arg internal "$internal_sg" --arg workers "$worker_sg" \
    '(.scale_policy.fixed_scale.size | tonumber) == 2
     and (.node_template.network_interface_specs[0].security_group_ids | sort)
         == ([$internal, $workers] | sort)' <<<"$resource" >/dev/null ||
    fail 'Проверьте количество узлов и их группы безопасности'
printf 'NODE_GROUP_ID=%s\n' "$resource_id"

yc_json managed-kubernetes cluster get-credentials --id "$cluster_id" --external \
    --kubeconfig "$KUBECONFIG" --context-name "$context" --force >/dev/null
kubectl --kubeconfig "$KUBECONFIG" config use-context "$context" >/dev/null
printf 'KUBECONFIG=%s\nKUBE_CONTEXT=%s\n' "$KUBECONFIG" "$context"

for ((attempt=1; attempt<=24; attempt++)); do
    if kubectl --kubeconfig "$KUBECONFIG" --context "$context" --request-timeout=8s get nodes -o json |
        jq -e '[.items[] | select(any(.status.conditions[]; .type == "Ready" and .status == "True"))]
               | length >= 2' >/dev/null; then
        printf 'Обе рабочие ноды готовы. Реестр registry.yandexcloud.net/%s\n' "$registry_id" >&2
        exit 0
    fi
    sleep 5
done
fail 'Нет двух готовых узлов. Проверьте ADMIN_CIDR, доступ к API и состояние платного стенда'
