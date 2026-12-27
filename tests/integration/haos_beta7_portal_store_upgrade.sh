#!/usr/bin/env bash
# The sole installed app is Portal from the pinned public Beta 6 Store tree.
# No witness, private/public Portal origin, credential, mail or Desktop is set up.
beta7_portal_store_upgrade() (
  set -euo pipefail
  beta7_synthetic_portal_store_context
  [[ $name =~ ^ltm-supervisor-[0-9]+-[0-9]+$ &&
     $app == local_ltm_portal_fixture_preview && $wanted == 2.0.0-beta.7 ]]
  local published_revision=b3c84a4d32e2294b10648fa71e585746e9751f37
  local old_app before_mount before_marker
  trap 'echo "LTM-PORTAL-STORE-UPGRADE stopped at: $phase" >&2' ERR
  local phase=prepare

  jq -e --arg slug "$slug" '.slug==$slug and .version=="0.1.11"' "$temp/old/$slug/config.json" >/dev/null
  wait_for 120 nested_isolated
  docker exec "$name" mkdir -p /mnt/supervisor/apps/local/ltm-test
  docker cp "$temp/old/$slug" "$name:/mnt/supervisor/apps/local/ltm-test/"
  bootstrap_supervisor

  running_portal() {
    local version=$1 source=$2 container
    app_info | jq -e --arg app "$app" --arg version "$version" '
      .slug == $app and .version == $version and .state == "started"' >/dev/null || return 1
    for container in "app_$app" "addon_$app"; do
      if docker exec "$name" docker inspect --format '{{.State.Running}} {{index .Config.Labels "org.opencontainers.image.revision"}}'           "$container" 2>/dev/null | grep -Fxq "true $source"; then
        docker exec "$name" docker inspect --format '{{json .NetworkSettings.Ports}}' "$container" |
          jq -e '((. // {}) | [.[] | select(. != null)] | length) == 0' >/dev/null || return 1
        if timeout 8 docker exec "$name" docker exec --user 10001:10001 "$container" python3 -c '
import json
from urllib.request import urlopen
with urlopen("http://127.0.0.1:8099/health", timeout=2) as reply:
    data = json.load(reply)
    assert reply.status == 200 and data["status"] == "ok" and data["synthetic_only"] is True
' >/dev/null 2>&1; then
          nested_app=$container
          return 0
        fi
      fi
    done
    return 1
  }

  portal_data_mount() {
    docker exec "$name" docker inspect --format       '{{range .Mounts}}{{if and (eq .Destination "/data") (eq .Type "bind")}}{{.Source}}{{end}}{{end}}' "$1"
  }

  marker() {
    docker exec "$name" docker exec --user 10001:10001 "$1" sh -euc '
      f=/data/ltm2-private-home/ci-beta7-store-marker
      if [ "$1" = create ]; then
        umask 077
        set -C
        printf "%s\n" "Fictional Portal Store upgrade canary" > "$f"
      fi
      test -f "$f" && test ! -L "$f"
      stat -c "%d:%i:%u:%g:%a" "$f"
      sha256sum "$f"
    ' sh "$2"
  }

  phase=published-portal-install
  wait_for 45 store_offers "$app" 0.1.11
  ha apps install "$app"
  ha apps start "$app"
  wait_for 60 running_portal 0.1.11 "$published_revision"
  old_app=$nested_app
  before_mount=$(portal_data_mount "$old_app")
  case "$before_mount" in
    /mnt/supervisor/apps/data/"$app"|/mnt/supervisor/addons/data/"$app") ;;
    *) return 1 ;;
  esac
  before_marker=$(marker "$old_app" create)
  echo 'Published Portal 0.1.11 is healthy; wrote an app-owned fictional marker.'
  phase=exact-store-offer
  ha apps stop "$app"
  replace_store_source "$stage" config.json
  wait_for 45 update_visible 0.1.11
  echo 'Supervisor reports 2.0.0-beta.7 offered as an in-place update of Portal 0.1.11.'
  phase=candidate-portal-update
  ha apps update "$app"
  ha apps start "$app"
  wait_for 60 running_portal "$wanted" "$revision"
  phase=check-persistent-portal-data
  [[ $(portal_data_mount "$nested_app") == "$before_mount" ]]
  [[ $(marker "$nested_app" read) == "$before_marker" ]]
  echo 'Upgraded Portal 2.0.0-beta.7 is healthy on the same data mount; fictional marker identity and hash match.'
  echo 'Portal Store upgrade only: no passkey or lending continuity was measured.'
)
