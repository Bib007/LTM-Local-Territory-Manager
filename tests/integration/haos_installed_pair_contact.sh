#!/usr/bin/env bash
# Exact app entry points on an internal network; no real Supervisor or host ports.
set -euo pipefail
portal_image=${1:?Portal app image}
desktop_image=${2:?Desktop app image}
browser_image=${3:-}
tag="ltm-app-peer-${GITHUB_RUN_ID:-local}-$$"
work="$(mktemp -d)"
network=
portal_volume=
desktop_volume=
volatile_volume=
cleanup() {
  docker rm -f "$tag-p" "$tag-d" >/dev/null 2>&1 || true
  if [ -n "$network" ]; then docker network rm "$network" >/dev/null || true; fi
  for volume in "$portal_volume" "$desktop_volume" "$volatile_volume"; do
    if [ -n "$volume" ]; then docker volume rm "$volume" >/dev/null || true; fi
  done
  rm -rf -- "$work"
}
trap cleanup EXIT
for image in "$portal_image" "$desktop_image"; do
  test "$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" = "$(git rev-parse HEAD)"
done
network="$(docker network create --internal --subnet 172.30.32.0/23 "$tag")"
portal_volume="$(docker volume create)"
desktop_volume="$(docker volume create)"
volatile_volume="$(docker volume create)"
desktop_mount="type=volume,source=$desktop_volume,target=/data"
portal_mount="type=volume,source=$portal_volume,target=/config/fictional-peer"
volatile_mount="type=volume,source=$volatile_volume,target=/tmp"
peer=/data/ltm-desktop-peer-fictional-beta1
opts=(--read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 96)
chmod 755 "$work"
printf '%s\n' '{"profile":"fictional_peer_only","origin":""}' >"$work/options.json"
chmod 644 "$work/options.json"
docker run --rm --network none "${opts[@]}" --user 0:0 --cap-add CHOWN \
  --mount "$desktop_mount" --mount "$portal_mount" --mount "$volatile_mount" \
  --entrypoint /bin/sh "$portal_image" -ec '
  mkdir -m 0700 /data/ltm-desktop-peer-fictional-beta1
  chmod 0700 /config/fictional-peer
  chmod 1777 /tmp
  chown 10001:10001 /data/ltm-desktop-peer-fictional-beta1 /config/fictional-peer'
docker run --rm --network none "${opts[@]}" --mount "$desktop_mount" --mount "$portal_mount" \
  --mount "$volatile_mount" --entrypoint python "$portal_image" \
  -m scripts.ltm2_haos_peer_bridge --private-fictional prepare /config/fictional-peer "$peer"
docker run --rm --network none "${opts[@]}" --user 0:0 --cap-add CHOWN --cap-add DAC_OVERRIDE --mount "$desktop_mount" \
  --entrypoint chown "$portal_image" -R 10002:10002 "$peer"
docker run --rm --network none "${opts[@]}" --user 10002:10002 --env PYTHONPATH=.:distrikt/app --mount "$desktop_mount" \
  --mount "$volatile_mount" --entrypoint python "$desktop_image" \
  -m scripts.ltm2_haos_peer_bridge --private-fictional prepare-journal "$peer"
docker run -d --name "$tag-d" --network "$network" --ip 172.30.32.11 \
  --network-alias local-ltm-desktop-fixture-beta1 "${opts[@]}" --cap-add CHOWN --cap-add SETUID --cap-add SETGID \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,mode=1777 --mount "$desktop_mount" "$desktop_image" >/dev/null

docker run -d --name "$tag-p" --network "$network" --ip 172.30.32.12 \
  --network-alias local-ltm-portal-fixture-beta1 "${opts[@]}" \
  --mount "$portal_mount,readonly" --mount "$volatile_mount" \
  --mount "type=bind,source=$work/options.json,target=/data/options.json,readonly" "$portal_image" >/dev/null
for role in "$tag-d" "$tag-p"; do
  test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$role")" = 0
done

ready=
for _ in {1..40}; do
  if docker logs "$tag-p" 2>/dev/null | grep -Fxq peer_listening; then
    ready=1
    break
  fi
  test "$(docker inspect --format '{{.State.Running}}' "$tag-p")" = true
  sleep .25
done
test "$ready" = 1

if [[ -n $browser_image ]]; then
  # The exact ingress fixture accepts only the Supervisor fixture IP. This
  # Chromium adapter has that address on an internal network, no host port.
  docker run --rm --network "$network" --ip 172.30.32.2 --read-only --cap-drop ALL \
    --security-opt no-new-privileges --pids-limit 256 --mount "$volatile_mount" \
    --mount "type=bind,source=$PWD/tests/integration/haos_desktop_operator_browser.py,target=/proof/operator-browser.py,readonly" \
    --entrypoint python "$browser_image" /proof/operator-browser.py
else
docker run --rm -i --network "$network" --ip 172.30.32.2 "${opts[@]}" --user 10002:10002 \
  --entrypoint python "$desktop_image" - <<'PY'
import json
import time
from http.client import HTTPConnection

user = {"name": "Fiktiv CI administrator", "password": "Fictional HAOS password 20!"}

def request(path, data=None, csrf=None, cookie=None):
    headers = {"X-Forwarded-Prefix": "/api/hassio_ingress/desktop-fictional-smoke-123"}
    if data is not None:
        headers.update({"Content-Type": "application/json", "X-LTM-HAOS-Desktop": "1"})
    if csrf:
        headers["X-Distrikt-Token"] = csrf
    if cookie:
        headers["Cookie"] = cookie
    conn = HTTPConnection("172.30.32.11", 8099, timeout=16)
    try:
        conn.request("GET" if data is None else "POST", path,
                     body=json.dumps(data) if data is not None else None, headers=headers)
        reply = conn.getresponse()
        assert reply.status == 200, (path, reply.status)
        return json.load(reply), reply.getheader("Set-Cookie")
    finally:
        conn.close()

for _ in range(25):
    try:
        bootstrap, _ = request("/api/bootstrap")
        break
    except OSError:
        time.sleep(.2)
else:
    raise RuntimeError("Desktop did not start")
request("/api/profiles/activate", {**user, "confirmation": "AKTIVÉR PROFILER"}, csrf=bootstrap["csrf"])
_, cookie = request("/api/login", user)
cookie = cookie.split(";", 1)[0]
session, _ = request("/api/bootstrap", cookie=cookie)
csrf = session["csrf"]
for action, data in [("portal.setup.enable", {}), ("portal.setup.address", {"origin": "https://portal.example.test"})]:
    state, _ = request("/api/state", csrf=csrf, cookie=cookie)
    request("/api/mutate", {"action": action, "data": data, "profile_snapshot": state["profile"]["snapshot"]},
            csrf=csrf, cookie=cookie)
result, _ = request("/api/portal/connection-test", {}, csrf=csrf, cookie=cookie)
assert result["result"]["transport"] == "fixture_quarantined", result["result"]["transport"]
PY
fi
test "$(timeout 15 docker wait "$tag-p")" = 0
docker logs "$tag-p" | grep -Fxq 'Private Portal peer trial ended. Synchronization remains disabled.'
echo 'Exact Desktop and Portal HAOS entry points contacted each other using pinned identities. Data sync remained closed.'
