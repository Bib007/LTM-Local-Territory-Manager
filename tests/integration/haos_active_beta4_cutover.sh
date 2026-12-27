#!/usr/bin/env bash
# Source beside the existing private Supervisor harness. Invoke only after
# its browser confirms an active fictional loan, and with exact package inputs.
active_beta4_cutover() (
  set -euo pipefail
  [[ $# == 7 && ${name:-} =~ ^ltm-supervisor-[0-9]+-[0-9]+$  ]] || return 1
  [[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted &&
     ( ${GITHUB_EVENT_NAME:-} == pull_request || ${GITHUB_EVENT_NAME:-} == push ) ]] || return 1
  if [[ ${GITHUB_EVENT_NAME:-} == push ]]; then
    beta7_synthetic_upgrade_context || return 1
  fi
  local newer_desktop=$1 newer_portal=$2 desktop_container=$3 portal_container=$4 copy_helper=$5
  local desktop_version=$6 portal_version=$7
  case "$desktop_version/$portal_version" in
    2.0.0-beta.6/0.1.11|2.0.0-beta.7/2.0.0-beta.7) ;;
    *) return 1 ;;
  esac
  local desk=local_distrikt_beta port=local_ltm_portal_fixture_preview
  local app slug wanted desk_mount port_mount desk_inode port_inode cold
  [[ $desktop_container =~ ^(addon|app)_local_distrikt_beta$ &&
     $portal_container =~ ^(addon|app)_local_ltm_portal_fixture_preview$ ]] || return 1
  [[ -f $newer_desktop/config.yaml && -f $newer_portal/config.json && -f $copy_helper ]] || return 1
  nested_isolated || return 1
  running_at() {
    ha apps info "$1" --raw-json | jq -e --arg app "$1" --arg version "$2" '
      .result=="ok" and .data.slug==$app and .data.version==$version and .data.state=="started"' >/dev/null
  }
  stopped_at() {
    ha apps info "$1" --raw-json | jq -e --arg app "$1" --arg version "$2" '
      .result=="ok" and .data.slug==$app and .data.version==$version and .data.state=="stopped"' >/dev/null
  }
  app_mount() {
    docker exec "$name" docker inspect --format       '{{range .Mounts}}{{if eq .Type "bind"}}{{printf "%s %s\n" .Destination .Source}}{{end}}{{end}}' "$1" |
      awk -v target="$2" '$1==target{print $2}'
  }
  running_container() {
    local container
    for container in "app_$1" "addon_$1"; do
      if [[ $(docker exec "$name" docker inspect --format '{{.State.Running}}' "$container" 2>/dev/null) == true ]]; then
        printf '%s\n' "$container"
        return
      fi
    done
    return 1
  }
  running_at "$desk" 2.0.0-beta.4 || return 1
  running_at "$port" 0.1.9 || return 1
  desk_mount=$(app_mount "$desktop_container" /data) || return 1
  port_mount=$(app_mount "$portal_container" /config) || return 1
  case "$desk_mount" in /mnt/supervisor/apps/data/"$desk"|/mnt/supervisor/addons/data/"$desk") ;; *) return 1;; esac
  case "$port_mount" in /mnt/supervisor/app_configs/"$port"|/mnt/supervisor/addon_configs/"$port") ;; *) return 1;; esac
  desk_inode=$(docker exec "$name" stat -c '%d:%i' "$desk_mount/ltm-deployment") || return 1
  port_inode=$(docker exec "$name" stat -c '%d:%i' "$port_mount/ltm-deployment") || return 1
  ha apps stop "$desk" || return 1
  ha apps stop "$port" || return 1
  wait_for 35 stopped_at "$desk" 2.0.0-beta.4 || return 1
  wait_for 35 stopped_at "$port" 0.1.9 || return 1
  cold=$(docker exec "$name" mktemp -d /mnt/supervisor/ltm-beta4-active.XXXXXXXX) || return 1
  [[ $cold =~ ^/mnt/supervisor/ltm-beta4-active[.][a-zA-Z0-9]{8}$ ]] || return 1
  docker exec -i "$name" bash -s -- "$desk_mount" "$port_mount" "$cold/checked" < "$copy_helper" || return 1
  slug=distrikt; app=$desk; wanted=$desktop_version
  replace_store_source "$newer_desktop" config.yaml || return 1
  wait_for 45 update_visible 2.0.0-beta.4 || return 1
  slug=ltm_portal_fixture_preview; app=$port; wanted=$portal_version
  replace_store_source "$newer_portal" config.json || return 1
  wait_for 45 update_visible 0.1.9 || return 1
  ha apps update "$port" || return 1
  ha apps update "$desk" || return 1
  ha apps start "$port" || return 1
  ha apps start "$desk" || return 1
  wait_for 45 running_at "$port" "$portal_version" || return 1
  wait_for 45 running_at "$desk" "$desktop_version" || return 1
  [[ $(app_mount "$(running_container "$desk")" /data) == "$desk_mount" &&
     $(app_mount "$(running_container "$port")" /config) == "$port_mount" &&
     $(docker exec "$name" stat -c '%d:%i' "$desk_mount/ltm-deployment") == "$desk_inode" &&
     $(docker exec "$name" stat -c '%d:%i' "$port_mount/ltm-deployment") == "$port_inode" ]] || return 1
  echo 'Both disposable apps updated on the same deployment volumes. Browser continuity still to check.'
)
