#!/usr/bin/env bash
# Use a dedicated internal Docker network matching Supervisor DNS and IPv4.
# No host ports, source trees, privileged app APIs or real app/data mounts.
set -euo pipefail
image=${1:?Supply the exact staged runtime image}
label="ltm-haos-peer-${GITHUB_RUN_ID:-local}-$$"
net=
portal_vol=
desktop_vol=
scratch_vol=
tmp=$(mktemp -d)
cleanup() {
  docker rm -f "$label-desktop" "$label-portal" >/dev/null 2>&1 || true
  if [ -n "$net" ]; then docker network rm "$net" >/dev/null || true; fi
  if [ -n "$portal_vol" ]; then docker volume rm "$portal_vol" >/dev/null || true; fi
  if [ -n "$desktop_vol" ]; then docker volume rm "$desktop_vol" >/dev/null || true; fi
  if [ -n "$scratch_vol" ]; then docker volume rm "$scratch_vol" >/dev/null || true; fi
  rm -rf -- "$tmp"
}
trap cleanup EXIT
net=$(docker network create --internal --subnet 172.30.32.0/23 "$label")
test "$(docker network inspect --format '{{.Internal}}' "$net")" = true
portal_vol=$(docker volume create)
desktop_vol=$(docker volume create)
scratch_vol=$(docker volume create)
scratch_mount="type=volume,source=$scratch_vol,target=/peer-scratch"
portal_mount="type=volume,source=$portal_vol,target=/portal-capsule"
desktop_mount="type=volume,source=$desktop_vol,target=/desktop-capsule"
flags=(--read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 96
       --tmpfs /tmp:rw,nosuid,nodev,size=64m,mode=1777)
module=(-m scripts.ltm2_haos_peer_bridge --private-fictional)
# Privilege is used only to set temporary Docker volume ownership with no network.
docker run --rm --network none --read-only --cap-drop ALL --cap-add CHOWN --user 0:0 \
  --mount "$portal_mount" --mount "$desktop_mount" --mount "$scratch_mount" --entrypoint /bin/sh "$image" \
  -ec 'chmod 0700 /portal-capsule /desktop-capsule /peer-scratch
       chown 10001:10001 /portal-capsule /desktop-capsule /peer-scratch'
docker run --rm --network none "${flags[@]}" --mount "$portal_mount" --mount "$desktop_mount" \
  --entrypoint python "$image" "${module[@]}" prepare /portal-capsule /desktop-capsule
docker run -d --name "$label-desktop" --network "$net" --ip 172.30.32.11 --network-alias local-ltm-desktop-fixture-beta1 \
  "${flags[@]}" --mount "$desktop_mount,readonly" --mount "$scratch_mount" --env TMPDIR=/peer-scratch --entrypoint sleep "$image" 90 >/dev/null

for mode in hello write; do
  docker run -d --name "$label-portal" --network "$net" --ip 172.30.32.12 --network-alias local-ltm-portal-fixture-beta1 \
    "${flags[@]}" --mount "$portal_mount,readonly" --entrypoint python "$image" \
    "${module[@]}" portal /portal-capsule --mode "$mode" >/dev/null
  for role in portal desktop; do
    test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$label-$role")" = 0
  done
  ready=
  for i in {1..40}; do
    if docker logs "$label-portal" 2>/dev/null | grep -Fxq peer_listening; then
      ready=1
      break
    fi
    if [ "$(docker inspect --format '{{.State.Running}}' "$label-portal")" != true ]; then
      docker logs "$label-portal" >&2
      exit 1
    fi
    sleep .25
  done
  test "$ready" = 1
  timeout 14 docker exec "$label-desktop" python "${module[@]}" desktop /desktop-capsule --mode "$mode" > "$tmp/desktop"
  test "$(timeout 14 docker wait "$label-portal")" = 0
  docker logs "$label-portal" > "$tmp/portal"
  # Compare observations from both endpoints in the exact staged image;
  # that image does not need network access for the comparison.
  chmod 755 "$tmp"
  chmod 644 "$tmp/portal" "$tmp/desktop"
  docker run --rm --network none "${flags[@]}" --mount "type=bind,source=$tmp,target=/proof,readonly" \
    --entrypoint python "$image" "${module[@]}" check /proof/portal /proof/desktop --mode "$mode"
  docker rm "$label-portal" >/dev/null
done
echo 'Two app-private endpoints agreed on TLS-bound A05 Hello; exchange stayed closed with no Portal writes.'
