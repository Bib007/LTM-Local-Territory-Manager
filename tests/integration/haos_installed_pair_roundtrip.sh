#!/usr/bin/env bash
# Exact app images, private Docker network, fixture-only control handoff.
set -euo pipefail
portal_image=${1:?Portal app image}
desktop_image=${2:?Desktop app image}
mode=${3:-private}
case "$mode" in
  private)
    existing=0
    portal_alias=local-ltm-portal-fixture-beta1
    desktop_alias=local-ltm-desktop-fixture-beta1
    portal_root=/opt/ltm/ltm2-fictional-v2
    desktop_root=/opt/ltm
    ;;
  existing-channel|supervisor-local)
    existing=1
    portal_alias=a688c396-ltm-portal-fixture-preview
    desktop_alias=9e5a50d1-distrikt-beta
    portal_root=/opt/ltm
    desktop_root=/opt/distrikt
    if [[ $mode == supervisor-local ]]; then
      portal_alias=local-ltm-portal-fixture-preview
      desktop_alias=local-distrikt-beta
    fi
    ;;
  *) exit 2 ;;
esac
tag="ltm-app-roundtrip-${GITHUB_RUN_ID:-local}-$$"
work="$(mktemp -d)"
network=
cleanup() {
  docker rm -f "$tag-d" "$tag-p" >/dev/null 2>&1 || true
  if [ -n "$network" ]; then docker network rm "$network" >/dev/null || true; fi
  rm -rf -- "$work"
}
trap cleanup EXIT
source_root="$(git rev-parse --show-toplevel)"
revision="$(git rev-parse HEAD)"
for image in "$portal_image" "$desktop_image"; do
  test "$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" = "$revision"
done
if [[ ! -d "$source_root/scripts/g41-fictional-marker/node_modules/miniflare" ]]; then
  echo 'The local independent witness package was not installed.' >&2
  exit 1
fi
node="$(readlink -f "$(command -v node)")"
install -d -m 700 "$work/control" "$work/data" "$work/witness"
network="$(docker network create --internal --subnet 172.30.32.0/23 "$tag")"
test "$(docker network inspect --format '{{.Internal}}' "$network")" = true
echo 'The round-trip network is internal; starting the two exact test images.'
common=(--network "$network" --read-only --cap-drop ALL --security-opt no-new-privileges
  --pids-limit 128 --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,nosuid,nodev,mode=1777
  --mount "type=bind,source=$work/control,target=/pair-control"
  --mount "type=bind,source=$work/data,target=/pair-data"
  --mount "type=bind,source=$source_root/tests/integration,target=/proof/tests/integration,readonly")
docker run -d --name "$tag-d" "${common[@]}" --ip 172.30.32.11 \
  --network-alias "$desktop_alias" --env LTM_HAOS_PEER_EXISTING="$existing" \
  --env "PYTHONPATH=$desktop_root:$desktop_root/distrikt/app" \
  --entrypoint python "$desktop_image" -P /proof/tests/integration/haos_staged_desktop_first_offer.py --internal-container >/dev/null
test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$tag-d")" = 0
echo 'Desktop test process started with no host ports.'

docker run --name "$tag-p" "${common[@]}" --ip 172.30.32.12 \
  --network-alias "$portal_alias" --env LTM_HAOS_PEER_EXISTING="$existing" \
  --mount "type=bind,source=$work/witness,target=/pair-witness" \
  --mount "type=bind,source=$source_root/scripts/g41-fictional-marker,target=/proof/scripts/g41-fictional-marker,readonly" \
  --mount "type=bind,source=$node,target=/usr/local/bin/node,readonly" \
  --env LTM_G41_WORKERD=1 --env LTM_HAOS_PEER_CONTAINER=1 \
  --env LTM_HAOS_PEER_PORTAL_STAGE="$portal_root" \
  --entrypoint python "$portal_image" -P -m unittest discover \
  -s /proof/tests/integration -p test_portal_haos_peer_bridge.py -k witnessed_offer -v
test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$tag-p")" = 0
test "$(timeout 10 docker wait "$tag-d")" = 0
echo 'Both exact HAOS container images issued and returned one fictional card and the Desktop return remained after reopening.'
