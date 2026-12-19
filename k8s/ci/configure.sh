#!/usr/bin/env bash
# Optional, only after deployment. No cloud admin credentials are sent to GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."
repo=kkochiyan/lab5-template
project=rsoi-lab5
export KUBECONFIG="${LAB5_KUBECONFIG:-$HOME/.kube/rsoi-lab5.yaml}"

if [[ ${1:-} != enable && ${1:-} != disable ]]; then
  echo 'Usage: bash k8s/ci/configure.sh enable|disable' >&2
  exit 2
fi
[[ $(gh repo view "$repo" --json viewerPermission --jq .viewerPermission) == ADMIN ]]
if [[ $1 == disable ]]; then
  gh variable delete LAB5_REGISTRY_ID -R "$repo"
  gh secret delete LAB5_PUSH_KEY -R "$repo"
  exit 0
fi

cloud=${CLOUD_ID:-$(yc config get cloud-id)}
folder=$(yc resource-manager folder get --name "$project" --cloud-id "$cloud" --format json |
  jq -er --arg cloud "$cloud" 'select(.cloud_id == $cloud and .labels.project == "rsoi-lab5") | .id')
registry=$(yc cloud-registry registry get --folder-id "$folder" --name "$project" --format json |
  jq -er --arg folder "$folder" 'select(.folder_id == $folder and .description == "Managed by rsoi-lab5") | .id')
[[ -n "$registry" ]]
k=(kubectl --context yc-rsoi-lab5 -n "$project")
"${k[@]}" get deployment gateway keycloak
"${k[@]}" apply -f k8s/ci/rbac.yaml

sa=$(yc iam service-account list --folder-id "$folder" --format json |
  jq -r '.[] | select(.name=="rsoi-lab5-publisher" and .labels.project=="rsoi-lab5") | .id')
if [[ -z "$sa" ]]; then
  sa=$(yc iam service-account create --name "$project-publisher" --folder-id "$folder" \
    --labels project="$project" --format json | jq -er '.id')
fi
yc cloud-registry registry add-access-binding --id "$registry" --folder-id "$folder" \
  --role cloud-registry.artifacts.pusher --service-account-id "$sa" >/dev/null
expires=$(python3 -c 'from datetime import datetime,timezone,timedelta; print((datetime.now(timezone.utc)+timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"))')
yc iam api-key create --folder-id "$folder" --service-account-id "$sa" \
  --expires-at "$expires" --scopes yc.cloud-registry.artifacts.push,yc.cloud-registry.artifacts.pull \
  --format json | jq -er '.secret' | gh secret set LAB5_PUSH_KEY -R "$repo"
gh variable set LAB5_REGISTRY_ID --body "$registry" -R "$repo"
echo "CI enabled for pushes to master. The registry key expires at $expires."
