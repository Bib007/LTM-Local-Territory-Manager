#!/usr/bin/env bash
# Exact-source container and dedicated Supervisor-style peer; not a Supervisor run.
set -euo pipefail
arch="$1"
case "$arch" in amd64) label=amd64;; arm64) label=aarch64;; *) exit 2;; esac
workspace="$(mktemp -d)"
network=
volume=
desktop=
cleanup() {
  if [ -n "$desktop" ]; then docker logs "$desktop" || true; docker rm -f "$desktop" >/dev/null || true; fi
  if [ -n "$network" ]; then docker network rm "$network" >/dev/null || true; fi
  if [ -n "$volume" ]; then docker volume rm "$volume" >/dev/null || true; fi
  rm -rf -- "$workspace"
}
trap cleanup EXIT
stage="$workspace/desktop"
python3 scripts/stage_haos_desktop_beta.py --commit "$(git rev-parse HEAD)" --output "$stage"
docker build --platform "linux/$arch" --build-arg BUILD_VERSION=2.0.0-beta.1 --build-arg "BUILD_ARCH=$label" \
  --label "org.opencontainers.image.revision=$(cat "$stage/source-commit.txt")" \
  -t ltm-desktop-haos-fixture:ci "$stage"
test "$(docker image inspect --format '{{.Architecture}}' ltm-desktop-haos-fixture:ci)" = "$arch"
network="$(docker network create --internal --subnet 172.30.32.0/24 ltm-beta-desktop-ingress-ci)"
volume="$(docker volume create)"

start() {
  desktop="$(docker run -d --network "$network" --ip 172.30.32.3 --read-only --cap-drop ALL \
    --cap-add CHOWN --cap-add SETUID --cap-add SETGID --security-opt no-new-privileges \
    --pids-limit 96 --mount "type=volume,source=$volume,target=/data" ltm-desktop-haos-fixture:ci)"
  test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$desktop")" = 0
}

journey() {
  docker run --rm -i --network "$network" --ip 172.30.32.2 --read-only --cap-drop ALL \
    --user 10002:10002 --entrypoint python3 ltm-desktop-haos-fixture:ci - "$1" <<'PY'
import json
import sys
import time
from http.client import HTTPConnection

prefix = "/api/hassio_ingress/" + "desktop-fictional-smoke-123"
mode = sys.argv[1]
test_user = {"name": "Fiktiv CI administrator", "password": "Fictional HAOS password 20!"}

def request(path, data=None, csrf=None, cookie=None):
    headers = {"X-Forwarded-Prefix": prefix}
    if data is not None:
        headers.update({"Content-Type": "application/json", "X-LTM-HAOS-Desktop": "1"})
    if csrf:
        headers["X-Distrikt-Token"] = csrf
    if cookie:
        headers["Cookie"] = cookie
    connection = HTTPConnection("172.30.32.3", 8099, timeout=3)
    try:
        connection.request("GET" if data is None else "POST", path,
                           body=json.dumps(data) if data is not None else None, headers=headers)
        r = connection.getresponse()
        raw = r.read()
        assert r.status == 200, (path, r.status)
        return json.loads(raw), dict(r.getheaders())
    finally:
        connection.close()

for attempt in range(25):
    try:
        view, _ = request("/api/bootstrap")
        break
    except OSError:
        if attempt == 24:
            raise
        time.sleep(2)

if mode == "seed":
    assert not view["profiles"]
    request("/api/profiles/activate", {**test_user, "confirmation": "AKTIVÉR PROFILER"}, csrf=view["csrf"])
else:
    assert mode == "restart" and view["profiles"]

_, headers = request("/api/login", test_user)
assert "Path=" + prefix + "/; Secure; HttpOnly; SameSite=Strict" in headers["Set-Cookie"]
cookie = headers["Set-Cookie"].split(";", 1)[0]
session, _ = request("/api/bootstrap", cookie=cookie)
assert session["signed_in"]
state, _ = request("/api/state", csrf=session["csrf"], cookie=cookie)
assert sorted(c["number"] for c in state["cards"]) == ["TEST-1", "TEST-2", "TEST-3"]

if mode == "seed":
    for action, data in [("portal.setup.enable", {}), ("portal.setup.address", {"origin": "https://portal.example.test"})]:
        state, _ = request("/api/state", csrf=session["csrf"], cookie=cookie)
        request("/api/mutate", {"action": action, "data": data, "profile_snapshot": state["profile"]["snapshot"]},
                csrf=session["csrf"], cookie=cookie)
else:
    assert state["settings"]["portal_setup"]["origin"] == "https://portal.example.test"

state, _ = request("/api/portal/connection-test", {}, csrf=session["csrf"], cookie=cookie)
assert state["result"]["transport"] == "unavailable"
print("Desktop administrator, fictional cards and private Portal settings checked; no sync claimed.")
PY
}
stop() {
  docker stop "$desktop" >/dev/null
  test "$(docker inspect --format '{{.State.ExitCode}}' "$desktop")" = 0
  docker rm "$desktop" >/dev/null
  desktop=
}
start
journey seed
stop
start
journey restart
stop
