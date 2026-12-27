#!/usr/bin/env bash
# Real Supervisor in its official disposable Docker-in-Docker devcontainer.
# This is not Home Assistant OS hardware, the remote Store, or the user's HA.
set -euo pipefail
umask 077
source tests/integration/haos_beta7_sandbox_context.sh
[[ ( $# == 2 || ( $# == 3 && ( $3 == --fresh-profile || $3 == --paired-full || $3 == --candidate-startup ||  $3 == --candidate-pair || $3 == --paired-targeted || $3 == --paired-owned-login || $3 == --paired-owned-cards || $3 == --existing-desktop || $3 == --existing-portal || $3 == --normal-journey || $3 == --shared-group-journey || $3 == --catalog-journey || $3 == --active-beta4-upgrade || $3 == --portal-store-upgrade ) ) ) &&
   $1 == --private-fictional && ${GITHUB_ACTIONS:-} == true &&
   ${RUNNER_ENVIRONMENT:-} == github-hosted ]] || exit 64
sandbox_upgrade=
sandbox_first_pair=
if [[ ${GITHUB_EVENT_NAME:-} != pull_request ]]; then
  beta7_synthetic_upgrade_context || exit 64
  case "${3:-}" in
    --active-beta4-upgrade) sandbox_upgrade=1 ;;
    --portal-store-upgrade) beta7_synthetic_portal_store_context || exit 64 ;;
    --normal-journey)
      beta7_synthetic_first_pair_context || exit 64
      sandbox_first_pair=1 ;;
    *) exit 64 ;;
  esac
fi
bundle=$2
fresh_profile=${3:-}
targeted_profile=
normal=
active_upgrade=
revision="$(git rev-parse HEAD)"
first_revision="$revision"
if [[ $fresh_profile == --active-beta4-upgrade ]]; then
  active_upgrade=1
  first_revision=5c3568664b0e42702cfe2740499088c17b1b95d7
  source tests/integration/haos_active_beta4_cutover.sh
fi
if [[ $fresh_profile == --portal-store-upgrade || $fresh_profile == --normal-journey || $fresh_profile == --shared-group-journey || $fresh_profile == --catalog-journey || $fresh_profile == --active-beta4-upgrade ]]; then
  normal=1
  normal_desktop_version=$(python3 -c 'from scripts.assemble_haos_beta1_manifest import PACKAGES; print(PACKAGES["desktop"][3])')
  normal_portal_version=$(python3 -c 'from scripts.assemble_haos_beta1_manifest import PACKAGES; print(PACKAGES["portal"][3])')
  source tests/integration/haos_normal_witness.sh
fi
if [[ $fresh_profile == --portal-store-upgrade ]]; then
  beta7_synthetic_portal_store_context || exit 64
  subject=$(git log -1 --format=%s)
elif [[ $fresh_profile == --paired-targeted ]]; then
  [[ ${GITHUB_HEAD_REF:-} == feature/ltm2-haos-congregation-beta &&
     $(git log -1 --format=%s) == '[supervisor-ci] paired-targeted '* ]] || exit 64
  targeted_profile=--targeted-first-card
  fresh_profile=--paired-full
elif [[ $fresh_profile == --candidate-startup || $fresh_profile == --candidate-pair || $fresh_profile == --paired-owned-login || $fresh_profile == --paired-owned-cards || $fresh_profile == --existing-desktop || $fresh_profile == --existing-portal || $fresh_profile == --normal-journey || $fresh_profile == --shared-group-journey || $fresh_profile == --catalog-journey || $fresh_profile == --active-beta4-upgrade ]]; then
  [[ ${GITHUB_HEAD_REF:-} == feature/ltm2-haos-congregation-beta || -n $sandbox_upgrade || -n $sandbox_first_pair ]] || exit 64
  subject=$(git log -1 --format=%s)
  [[ $subject == "[supervisor-ci] ${fresh_profile#--} "* ||
     ( $fresh_profile == --shared-group-journey && ${LTM_CI_JOURNEY:-} == shared-receipt &&
       $subject == '[supervisor-ci] active-beta4-upgrade '* ) ||
     ( $fresh_profile == --normal-journey && ${LTM_CI_JOURNEY:-} == shared-receipt &&
       ( $subject == '[supervisor-ci] catalog-journey v3-three-card-and-f71 '* ||
         $subject == '[supervisor-ci] catalog-journey v3-shared-owned-normal and-reviewed-f71 '* ) ) ]] || exit 64
else
  [[ ${GITHUB_HEAD_REF:-} == feature/ltm2-g41-fictional-pair-marker ]] || exit 64
fi
# Only an explicitly labeled, private hosted normal journey can opt in.
# The release archives above this test boundary are not edited.
unset LTM_CI_E67_MOBILE_MAP
if [[ $fresh_profile == --normal-journey && ${LTM_CI_JOURNEY:-} == primary &&
      $subject == '[supervisor-ci] normal-journey e67-mobile-map '* ]]; then
  export LTM_CI_E67_MOBILE_MAP=1
fi
unset LTM_CI_REVIEWED_STATS
if [[ $fresh_profile == --normal-journey && ${LTM_CI_JOURNEY:-} == primary &&
      $subject == '[supervisor-ci] normal-journey e69-reviewed-detail '* ]]; then
  export LTM_CI_REVIEWED_STATS=1
fi
unset LTM_CI_ORIGIN_RESTART LTM_CI_ORIGIN_ADOPTION
if [[ $fresh_profile == --normal-journey &&
      $subject == '[supervisor-ci] normal-journey origin-off-restart '* ]]; then
  export LTM_CI_ORIGIN_RESTART=1
  if [[ $subject == '[supervisor-ci] normal-journey origin-off-restart adoption '* ]]; then
    export LTM_CI_ORIGIN_ADOPTION=1
  fi
fi
unset LTM_CI_F31_FIRST_PAIRING LTM_CI_F31_DESKTOP_WITNESS LTM_CI_F31_PORTAL_WITNESS
if [[ $fresh_profile == --normal-journey &&
      $subject == '[supervisor-ci] normal-journey f31-first-pairing '* ]]; then
  export LTM_CI_F31_FIRST_PAIRING=1
  if [[ $subject == '[supervisor-ci] normal-journey f31-first-pairing desktop-witness '* ]]; then
    export LTM_CI_F31_DESKTOP_WITNESS=1
    if [[ $subject == '[supervisor-ci] normal-journey f31-first-pairing desktop-witness portal-inputs '* ]]; then
      export LTM_CI_F31_PORTAL_WITNESS=1
    fi
  fi
fi
unset LTM_F32_NO_NETWORK_MAIL LTM_CI_LEGACY_MAIL_MIGRATION LTM_CI_F71_REVIEWED_TRANSFER LTM_CI_F71_REVIEW_PROBE LTM_CI_F71_CLOSED_HISTORY LTM_CI_F71_MAIL_CAPTURE LTM_CI_F71_EXPIRED_MAIL
if [[ $fresh_profile == --normal-journey &&
      $(git log -1 --format=%s) == '[supervisor-ci] normal-journey f32-reset '* ]]; then
  export LTM_F32_NO_NETWORK_MAIL=1
elif [[ $fresh_profile == --normal-journey &&
        $(git log -1 --format=%s) == '[supervisor-ci] normal-journey legacy-mail-migration '* ]]; then
  export LTM_F32_NO_NETWORK_MAIL=1 LTM_CI_LEGACY_MAIL_MIGRATION=1
fi
if [[ $fresh_profile == --normal-journey &&
      ( $subject == '[supervisor-ci] normal-journey f71-reviewed-transfer '* ||
        ( ${LTM_CI_JOURNEY:-} == shared-receipt &&
          $subject == '[supervisor-ci] catalog-journey v3-shared-owned-normal and-reviewed-f71 '* ) ) ]]; then
  export LTM_CI_F71_REVIEWED_TRANSFER=1
  if [[ $subject == '[supervisor-ci] normal-journey f71-reviewed-transfer stock-mail '* ]]; then
    export LTM_CI_F71_MAIL_CAPTURE=1
    if [[ $subject == '[supervisor-ci] normal-journey f71-reviewed-transfer stock-mail expired-code '* ]]; then
      export LTM_CI_F71_EXPIRED_MAIL=1
    fi
  elif [[ $subject == '[supervisor-ci] normal-journey f71-reviewed-transfer review-probe '* ]]; then
    export LTM_CI_F71_REVIEW_PROBE=1
  elif [[ $subject == '[supervisor-ci] normal-journey f71-reviewed-transfer closed-history '* ]]; then
    export LTM_CI_F71_CLOSED_HISTORY=1
  fi
fi
legacy_mail_options() {
  PYTHONPATH=tests/integration python3 -B -c '
import json, sys
from f32_supervisor_mail import LEGACY_OPTIONS
value = json.load(sys.stdin)
value["options"].update(LEGACY_OPTIONS)
json.dump(value, sys.stdout)
'
}
paired_full=
if [[ $fresh_profile == --paired-full ]]; then
  paired_full=1
  source tests/integration/haos_paired_witness_setup.sh
fi
portal_args=()
desktop_args=()
owned_login=
if [[ $fresh_profile == --paired-owned-login || $fresh_profile == --paired-owned-cards ]]; then
  owned_login=1
  portal_args+=(--ci-owned-login)
  desktop_args+=(--ci-owned-login)
  source tests/integration/haos_paired_witness_setup.sh
fi
witness_profile=--owned-login
owned_args=()
if [[ $fresh_profile == --paired-owned-cards ]]; then
  portal_args+=(--ci-owned-cards)
  desktop_args+=(--ci-owned-cards)
  witness_profile=--owned-cards
  owned_args+=(--owned-cards)
fi
[[ -n $fresh_profile ]] || portal_args+=(--ci-local-peer)
echo "Exact Supervisor source commit: $(git rev-parse HEAD)"
image=ghcr.io/home-assistant/devcontainer@sha256:5f035ed098b61fc4ea2a9f8da476b09f701c4a12aec3b99cc93d37d80398ed04
old=27da3ae7e89c2cfdc64ac6f8c4e764ee80eaa620
if [[ $fresh_profile == --portal-store-upgrade ]]; then
  old=9a7fb4afdbccb0a7858c00ee3c39d1275349570f
  [[ $(git rev-parse "$old:ltm_portal_fixture_preview") == 5e64a14986214d29812c09b281bff3bcc0734b6c ]]
fi
slug=ltm_portal_fixture_preview
app=local_$slug
nested_app=
temp="$(mktemp -d "${RUNNER_TEMP:?}/ltm-supervisor.XXXXXXXX")"
name="ltm-supervisor-${GITHUB_RUN_ID:?}-$$"
stage=
passkey_browser=
cleanup() {
  if [[ -n $passkey_browser ]]; then
    kill "$passkey_browser" 2>/dev/null || true
    wait "$passkey_browser" 2>/dev/null || true
  fi
  docker rm -f -v "$name" >/dev/null 2>&1 || true
  docker image rm "${portal_copy:-$name-portal:rehearsal}" "${desktop_copy:-$name-desktop:rehearsal}" >/dev/null 2>&1 || true
  rm -rf -- "$temp"
  if [[ -n $stage ]]; then rm -rf -- "$(dirname "$stage")"; fi
}
trap cleanup EXIT
mkdir "$temp/old"
# Only image source files need conventional modes. The surrounding temporary
# directories remain 0700, and later app-data fixtures inherit umask 077.
(umask 022; git archive "$old" -- "$slug" | tar -xf - -C "$temp/old")
if [[ -n $normal ]]; then
  revision="$(git rev-parse HEAD)"
  python3 scripts/build_normal_haos_beta1.py --expected-revision "$revision" --portal-bundle "$bundle" \
    --expected-bundle-sha256 "$(sha256sum "$bundle" | cut -d' ' -f1)" --output "$temp/normal-packages"
  normal_stage="$temp/normal-packages"
  if [[ -n $active_upgrade ]]; then
    successor_versions=${LTM_ACTIVE_BETA4_EXPECTED_VERSIONS:-2.0.0-beta.6/0.1.11}
    case "$successor_versions" in
      2.0.0-beta.6/0.1.11|2.0.0-beta.7/2.0.0-beta.7) ;;
      *) exit 64 ;;
    esac
    successor_desktop_version=${successor_versions%/*}
    successor_portal_version=${successor_versions#*/}
    [[ $normal_desktop_version == "$successor_desktop_version" && $normal_portal_version == "$successor_portal_version" ]]
    mkdir "$temp/successor-portal" "$temp/successor-desktop"
    (umask 022; tar -xzf "$normal_stage/LTM-Portal-$successor_portal_version-HAOS.tar.gz" -C "$temp/successor-portal")
    (umask 022; tar -xzf "$normal_stage/LTM-Desktop-$successor_desktop_version-HAOS.tar.gz" -C "$temp/successor-desktop")
    normal_stage="${LTM_ACTIVE_BETA4_BASELINE:?}"
    normal_desktop_version=2.0.0-beta.4
    normal_portal_version=0.1.9
    (
      cd "$normal_stage"
      printf '%s\n' \
        'e6d6f173bb2bed489662f21037fa0e5f0cd50c6b124ab619361c85e94693708c  LTM-Desktop-2.0.0-beta.4-HAOS.tar.gz' \
        'baeecc46af87e5ec76a0d6b8add486614854f8784642809eb26ddf5440d1cd30  LTM-Portal-0.1.9-HAOS.tar.gz' |
        sha256sum --check --status
    )
  fi
  mkdir "$temp/normal-portal" "$temp/normal-desktop"
  (umask 022; tar -xzf "$normal_stage/LTM-Portal-$normal_portal_version-HAOS.tar.gz" -C "$temp/normal-portal")
  (umask 022; tar -xzf "$normal_stage/LTM-Desktop-$normal_desktop_version-HAOS.tar.gz" -C "$temp/normal-desktop")
  stage="$temp/normal-portal/$slug"
  if [[ ${LTM_CI_F71_REVIEWED_TRANSFER:-} == 1 && ${LTM_CI_F71_MAIL_CAPTURE:-} != 1 ]]; then
    [[ $fresh_profile == --normal-journey && -z $active_upgrade ]] || exit 64
    install -m 0644 tests/integration/f71_supervisor_transfer_sink.py "$stage/f71_supervisor_transfer_sink.py"
    cat >> "$stage/Dockerfile" <<'F71_OVERLAY'
COPY f71_supervisor_transfer_sink.py /opt/ltm/f71_supervisor_transfer_sink.py
ENV LTM_CI_F71_TRANSFER_OVERLAY=1
ENTRYPOINT ["python", "-I", "/opt/ltm/f71_supervisor_transfer_sink.py"]
F71_OVERLAY
  fi
  if [[ ${LTM_F32_NO_NETWORK_MAIL:-} == 1 || ${LTM_CI_F71_MAIL_CAPTURE:-} == 1 ]]; then
    # Keep this opt-in on the disposable normal journey; do not touch either
    # release archive or install an overlay on any other image or environment.
    [[ $fresh_profile == --normal-journey && -z $active_upgrade ]] || exit 64
    overlay="$temp/normal-desktop/distrikt"
    original='exec python3 -I /opt/distrikt/normal_private_beta.py'
    [[ $(grep -Fxc "$original" "$overlay/run.sh") == 1 ]]
    install -m 0644 tests/integration/f32_supervisor_mail.py "$overlay/f32_supervisor_mail.py"
    sed -i 's@^exec python3 -I /opt/distrikt/normal_private_beta\.py$@exec python3 -I /opt/distrikt/f32_supervisor_mail.py@' "$overlay/run.sh"
    cat >> "$overlay/Dockerfile" <<'F32_OVERLAY'
COPY f32_supervisor_mail.py /opt/distrikt/f32_supervisor_mail.py
ENV LTM_CI_F32_MAIL_OVERLAY=1
F32_OVERLAY
    if [[ ${LTM_CI_F71_MAIL_CAPTURE:-} == 1 ]]; then
      printf '\nENV LTM_CI_F71_MAIL_CAPTURE=1\n' >> "$overlay/Dockerfile"
    fi
  fi
  if [[ $fresh_profile == --catalog-journey ]]; then
    # Mutate only this disposable extraction, never the checked release archive.
    printf '\nENV LTM_CATALOG_SUPERVISOR_REHEARSAL=1\n' >> "$stage/Dockerfile"
    if [[ ${LTM_CI_CATALOG_V3:-} == 1 ]]; then
      printf '\nENV LTM_CATALOG_V3_SUPERVISOR_REHEARSAL=1\n' >> "$stage/Dockerfile"
      printf '\nENV LTM_CATALOG_SUPERVISOR_REHEARSAL=1\nENV LTM_CATALOG_V3_SUPERVISOR_REHEARSAL=1\n' \
        >> "$temp/normal-desktop/distrikt/Dockerfile"
    elif [[ ${LTM_CI_CATALOG_V3_OWNED:-} == 1 || ${LTM_CI_CATALOG_V3_SHARED_OWNED:-} == 1 ]]; then
      [[ ( ${LTM_CI_CATALOG_V3_OWNED:-} == 1 && ${LTM_CI_CATALOG_V3_SHARED_OWNED:-} != 1 &&
           $subject == '[supervisor-ci] catalog-journey v3-owned-normal '* ) ||
         ( ${LTM_CI_CATALOG_V3_SHARED_OWNED:-} == 1 && ${LTM_CI_CATALOG_V3_OWNED:-} != 1 &&
           $subject == '[supervisor-ci] catalog-journey v3-shared-owned-normal '* ) ]] || exit 64
      # Fixture-only ACK5 read proof for the preceding second V2 card, not the
      # old V3 writer/action flag. Third-card routes remain ordinary.
      printf '\nENV LTM_CATALOG_UNCLAIMED_ACK5_FIXTURE=1\n' >> "$stage/Dockerfile"
      printf '\nENV LTM_CATALOG_SUPERVISOR_REHEARSAL=1\nENV LTM_CATALOG_UNCLAIMED_ACK5_FIXTURE=1\n' \
        >> "$temp/normal-desktop/distrikt/Dockerfile"
    fi
  fi
else
stage="$(
  umask 022
  python3 -m scripts.stage_haos_device_preview --private-fictional --public-tunnel --paired-connection "${portal_args[@]}" \
    --expected-revision "$(git rev-parse HEAD)" --bundle "$bundle" \
    --expected-bundle-sha256 "$(sha256sum "$bundle" | cut -d' ' -f1)"
)"
fi
# Supervisor builds both images as root; Portal reads migrations after
# permanently dropping to UID 10001. Reject unusable contexts before CI boot.
for source in "$temp/old/$slug" "$stage"; do
  [[ -r "$source/portal/migrations/001_initial.sql" ]]
  [[ -z $(find "$source" -mindepth 1 -type d ! -perm -001 -print -quit) ]]
  [[ -z $(find "$source" -mindepth 1 -type f ! -perm -004 -print -quit) ]]
done
if [[ -n $fresh_profile ]]; then
  [[ ! -e "$stage/ci-local-peer" ]]
  stage_manifest="$stage/stage.json"
  [[ -z $normal ]] || stage_manifest="$temp/normal-portal/haos-release-input.json"
  jq -e --arg revision "$first_revision" '.source_revision == $revision' "$stage_manifest" >/dev/null
fi
wanted="$(jq -er .version "$stage/config.json")"
[[ $wanted == "$([[ -n $normal ]] && echo "$normal_portal_version" || echo 0.1.6)" && $(basename "$stage") == "$slug" ]]
stage_fresh_desktop() {
  desktop_stage="$(
    umask 022
    python3 -m scripts.stage_private_haos_beta10_upgrade --private-fictional --paired-connection --fresh-fictional-profile \
      --commit "$(git rev-parse HEAD)" --output "$temp/desktop-candidate" "${desktop_args[@]}"
  )/distrikt"
  [[ -f "$desktop_stage/fresh-fictional-profile" && ! -e "$desktop_stage/ci-restart.json" ]]
  [[ $(cat "$desktop_stage/source-commit.txt") == "$first_revision" ]]
  grep -Fx '  8788/tcp: null' "$desktop_stage/config.yaml" >/dev/null
}
if [[ -n $paired_full ]]; then
  stage_fresh_desktop
  fixture="$(set -e; paired_witness_prepare "$temp" "$stage" "$desktop_stage" "$targeted_profile")"
fi
outer_id="$(docker info --format '{{.ID}}')"
docker pull "$image"
# Only official software is privileged, on a fresh hosted Linux VM. No host
# Docker socket or worktree bind, no mapped ports, credentials, or reused data.
docker run -d --name "$name" --privileged \
  --env SUPERVISOR_CHANNEL=stable \
  --env WORKSPACE_DIRECTORY=/mnt/supervisor/apps/local/ltm-test \
  --volume /var/lib/docker --volume /var/lib/containerd --volume /mnt/supervisor --tmpfs /tmp \
  "$image" >/dev/null
ha() { timeout 300 docker exec "$name" ha "$@"; }
reload_test_store() {
  local output
  if output="$(ha store reload 2>&1)"; then
    printf '%s\n' "$output"
    return 0
  fi
  printf '%s\n' "$output" >&2
  # The official CLI can time out while the isolated Store request is still
  # completing. This read-only rescan is idempotent. Allow one retry for
  # that precise transport timeout, never for a Supervisor rejection.
  if [[ $output != *'context deadline exceeded (Client.Timeout exceeded while awaiting headers)'* ]]; then
    return 1
  fi
  sleep 10
  echo 'Retrying the disposable Store rescan once after a CLI timeout.'
  ha store reload
}
wait_for() {
  local until=$((SECONDS + $1))
  shift
  until "$@"; do
    if (( SECONDS >= until )); then return 1; fi
    sleep 5
  done
}
nested_isolated() {
  local inner
  inner="$(timeout 8 docker exec "$name" docker info --format '{{.ID}}' 2>/dev/null)" || return 1
  [[ -n $inner && $inner != "$outer_id" ]]
}
ready() {
  timeout 12 docker exec "$name" ha supervisor info --raw-json 2>/dev/null |
    jq -e '.result == "ok" and (.data.version | type == "string")' >/dev/null
}
store_offers() {
  local slug=$1 version=$2
  timeout 12 docker exec "$name" ha store apps --raw-json 2>/dev/null |
    jq -e --arg slug "$slug" --arg version "$version" '
      .result == "ok" and any((.data.addons // .data.apps // [])[];
        .slug == $slug and (.version // .version_latest) == $version)' >/dev/null
}
bootstrap_supervisor() {
  docker exec "$name" bash devcontainer_bootstrap
  docker exec -d "$name" bash -c 'supervisor_run >/tmp/ltm-supervisor-bootstrap.log 2>&1'
  if ! wait_for 360 ready; then
    echo 'The official devcontainer did not provide a ready Supervisor; no app was started.' >&2
    docker exec "$name" bash -c 'tail -20 /tmp/ltm-supervisor-bootstrap.log' >&2 || true
    return 1
  fi
  echo 'Official isolated Supervisor ready (not a physical HAOS system).'
}

app_info() {
  ha apps info "$app" --raw-json | jq -e '
    if .result != "ok" then error("Supervisor app info unavailable")
    else .data | {slug, version, version_latest, update_available, state} end'
}
replace_store_source() {
  # Stage after Supervisor bootstrap in the same repository filesystem. Avoid
  # relying on /tmp surviving bootstrap or on a cross-mount rename.
  local source=$1 manifest=$2 repo_dir incoming
  case "$manifest" in config.json|config.yaml) ;; *) return 64 ;; esac
  repo_dir=/mnt/supervisor/apps/local/ltm-test
  incoming="$repo_dir/.ltm-portal-ci-incoming"
  docker exec "$name" mkdir "$incoming"
  docker cp "$source/." "$name:$incoming/"
  docker exec "$name" bash -ec '
    current=$1/$2
    incoming=$3
    retired=$1/.ltm-portal-ci-retired
    manifest=$4
    if [[ ! -f $current/$manifest || ! -f $incoming/$manifest || -e $retired ]]; then
      echo "Missing expected synthetic Store sources or unexpected retired directory." >&2
      exit 1
    fi
    mv -T -- "$current" "$retired"
    mv -T -- "$incoming" "$current"
    touch -- "$current/$manifest"
    # Remove only disposable source files, never the installed app or its /data.
    rm -r -- "$retired"
  ' bash "$repo_dir" "$slug" "$incoming" "$manifest"
  echo 'Replaced only the local Store sources; reloading the Store.'
  if ! reload_test_store; then
    echo 'Supervisor rejected Store reload after replacing synthetic sources.' >&2
    app_info >&2 || true
    return 1
  fi
  echo 'Supervisor accepted Store reload; checking the offered version.'
}
update_visible() {
  app_info | jq -e --arg app "$app" --arg old "$1" --arg version "$wanted" '
    .slug == $app and .version == $old and .version_latest == $version and .update_available == true' >/dev/null
}
if [[ $fresh_profile == --portal-store-upgrade ]]; then
  source tests/integration/haos_beta7_portal_store_upgrade.sh
  beta7_portal_store_upgrade
  exit 0
fi

if [[ $fresh_profile == --normal-journey &&
      ( $subject == '[supervisor-ci] normal-journey f31-empty-install '* ||
        ( ${LTM_CI_JOURNEY:-} == shared-receipt &&
          $subject == '[supervisor-ci] normal-journey f31-first-pairing '* ) ) ]]; then
  desktop_stage="$temp/normal-desktop/distrikt"
  [[ $(cat "$desktop_stage/source-commit.txt") == "$revision" ]]
  wait_for 120 nested_isolated
  docker exec "$name" mkdir -p /mnt/supervisor/apps/local/ltm-test
  # Only the unaltered candidate Desktop is present. No historical workspace,
  # copied credentials/data, witness or Portal package enters this test.
  docker cp "$desktop_stage" "$name:/mnt/supervisor/apps/local/ltm-test/"
  bootstrap_supervisor
  wait_for 35 store_offers local_distrikt_beta "$normal_desktop_version"
  ha apps install local_distrikt_beta
  PYTHONPATH=.:distrikt/app python3 tests/integration/haos_f31_empty_install.py "$name" "$revision"
  exit 0
fi

if [[ $fresh_profile == --candidate-startup || $fresh_profile == --candidate-pair || -n $owned_login ]]; then
  stage_fresh_desktop
  if [[ -n $owned_login ]]; then
    setup="$(set -e; paired_witness_prepare "$temp" "$stage" "$desktop_stage" "$witness_profile")"
    [[ -f $setup && ! -L $setup ]]
  fi
  mkdir "$temp/candidate-test"
  cp -a "$desktop_stage" "$temp/candidate-test/distrikt"
  # A disposable-config default only; the hashed source stage stays untouched.
  sed -i 's/^  password: ""$/  password: "ci-fictional-candidate-only"/' "$temp/candidate-test/distrikt/config.yaml"
  grep -Fx '  password: "ci-fictional-candidate-only"' "$temp/candidate-test/distrikt/config.yaml" >/dev/null
  wait_for 120 nested_isolated
  docker exec "$name" mkdir -p /mnt/supervisor/apps/local/ltm-test
  docker cp "$stage" "$name:/mnt/supervisor/apps/local/ltm-test/"
  docker cp "$temp/candidate-test/distrikt" "$name:/mnt/supervisor/apps/local/ltm-test/"
  bootstrap_supervisor
  if [[ -n $owned_login ]]; then
    paired_witness_start "$name" "$temp" "$outer_id"
  fi
  # The local Store was populated before boot. A reload also contacts
  # unrelated remote catalogues and can outlive the HA CLI timeout.
  candidates_indexed() {
    store_offers "$app" 0.1.6 && store_offers local_distrikt_beta 2.0.0-beta.1
  }
  if ! wait_for 35 candidates_indexed; then
    # Request a single scan; only the two exact local entries count as ready.
    timeout 150 docker exec "$name" docker exec hassio_cli sh -ec '
      test -n "$SUPERVISOR_TOKEN"
      wget -T 135 -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
        --header "Content-Type: application/json" --post-data "{}" http://supervisor/store/reload
    ' | jq -e '.result == "ok"' >/dev/null || echo "Store rescan unconfirmed; checking both exact local versions."
    wait_for 90 candidates_indexed
  fi
  echo "Supervisor Store offers both exact local candidate versions."

  candidate_ready() {
    local id=$1 version=$2 port=$3 path=$4 role=$5 container
    timeout 12 docker exec "$name" ha apps info "$id" --raw-json 2>/dev/null |
      jq -e --arg version "$version" '
         .result == "ok" and .data.version == $version and .data.state == "started"' >/dev/null || return 1
    for container in "app_$id" "addon_$id"; do
      if timeout 8 docker exec "$name" docker exec "$container" python3 -c '
import json, sys, urllib.request
role, url = sys.argv[1:]
with urllib.request.urlopen(url, timeout=2) as reply:
    value = json.load(reply)
if role == "portal":
    assert value["status"] == "ok" and value["synthetic_only"] is True
else:
    from pathlib import Path
    assert Path("/data/ltm-2.0-beta-fictional/profile.json").is_file()
' "$role" "http://127.0.0.1:$port/$path" 2>/dev/null; then
        return 0
      fi
    done
    return 1
  }

  desktop_id=local_distrikt_beta
  for tuple in "$app 0.1.6" "$desktop_id 2.0.0-beta.1"; do
    read -r id version <<< "$tuple"
    wait_for 45 store_offers "$id" "$version"
    ha apps install "$id"
    if [[ $fresh_profile == --candidate-pair || -n $owned_login ]]; then
      opts='{"options":{"congregation_peer_transport":true,"private_device_login":false,"public_beta_login":false}}'
      if [[ $id == "$desktop_id" ]]; then
        opts='{"options":{"congregation_peer_transport":true,"password":"ci-fictional-candidate-only","access_host":"homeassistant.local","drift_status":false,"private_pc_browser":false}}'
      fi
      timeout 20 docker exec "$name" docker exec hassio_cli sh -ec '
        test -n "$SUPERVISOR_TOKEN"
        wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
          --header "Content-Type: application/json" --post-data "$1" \
          "http://supervisor/addons/$2/options"
      ' sh "$opts" "$id" | jq -e '.result == "ok"' >/dev/null
    fi
    echo "Starting installed $id with the selected Supervisor settings."
    ha apps start "$id"
  done
  wait_for 45 candidate_ready "$app" 0.1.6 8099 health portal
  wait_for 45 candidate_ready "$desktop_id" 2.0.0-beta.1 8788 api/ping desktop
  if [[ -n $owned_login ]]; then
    PYTHONPATH=.:distrikt/app python3 tests/integration/haos_supervisor_owned_startup.py "$name" "$setup" "${owned_args[@]}"
    if [[ $fresh_profile == --paired-owned-cards ]]; then
      echo 'Private installed login, card journey, Desktop receipt and restart checked. Nothing was released.'
    else
      echo 'Private installed login and restart checked. This mode does not verify card exchange or release.'
    fi
    exit 0
  fi
  if [[ $fresh_profile == --candidate-pair ]]; then
    PYTHONPATH=.:distrikt/app python3 tests/integration/haos_supervisor_operator_pair.py       "$name" "$temp" enroll
  fi
  ha apps restart "$app"
  ha apps restart "$desktop_id"
  wait_for 45 candidate_ready "$app" 0.1.6 8099 health portal
  wait_for 45 candidate_ready "$desktop_id" 2.0.0-beta.1 8788 api/ping desktop
  echo "Both candidates from $(git rev-parse HEAD) were installed, started and restarted by disposable Supervisor."
  if [[ $fresh_profile == --candidate-pair ]]; then
    PYTHONPATH=.:distrikt/app python3 tests/integration/haos_supervisor_operator_pair.py       "$name" "$temp" verify-restart
    echo 'Matching paired registries reopened after Supervisor restarted both apps. No card sync or release was tested.'
  else
    echo 'Fresh fictional profiles only. No pairing, beta upgrade, public Portal or release was tested.'
  fi
  exit 0
fi

# Put both historical source trees in the Store before it first indexes them.
# A later reload must not race publication of the historical Desktop source.
legacy=188bc0d6fe06d0f57c3c76773da1f2433ae828c5
mkdir "$temp/desktop-old"
(umask 022; git archive "$legacy" -- distrikt | tar -xf - -C "$temp/desktop-old")
# The legacy app enforces at least 12 characters even on an empty profile,
# but its shipped default is empty. Supply ordinary fictional first-run
# options through the test Store manifest; keep the shipped executable exact.
python3 - "$temp/desktop-old/distrikt/config.yaml" <<'PYCONFIG'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
replacements = (
    ('  password: ""\n', '  password: "ci-fictional-beta10-only"\n'),
    ('  drift_status: true\n', '  drift_status: false\n'),
)
for old, new in replacements:
    if source.count(old) != 1:
        raise SystemExit("Unexpected historical Desktop fixture defaults")
    source = source.replace(old, new)
path.write_text(source)
PYCONFIG
wait_for 120 nested_isolated
docker exec "$name" mkdir -p /mnt/supervisor/apps/local/ltm-test
docker cp "$temp/old/$slug" "$name:/mnt/supervisor/apps/local/ltm-test/"
docker cp "$temp/desktop-old/distrikt" "$name:/mnt/supervisor/apps/local/ltm-test/"
bootstrap_supervisor
if [[ -n $normal ]]; then
  normal_witness_start "$name" "$temp" "$outer_id" "$fresh_profile"
fi
if [[ -n $paired_full ]]; then
  paired_witness_start "$name" "$temp" "$outer_id"
fi
reload_test_store
if [[ $fresh_profile != --existing-desktop ]]; then
if ! wait_for 45 store_offers "$app" 0.1.4; then
  echo 'The local Store did not offer the exact historical Portal build.' >&2
  exit 1
fi
ha apps install "$app"
ha apps start "$app"
fi
portal_home_ready() {
  local candidate
  # The upstream Supervisor uses app_<slug> and can migrate addon_<slug>
  # from a previous installation. Neither name may point at host Docker.
  for candidate in "app_$app" "addon_$app"; do
    if timeout 8 docker exec "$name" docker exec --user 10001:10001 "$candidate" test -d /data/ltm2-private-home 2>/dev/null; then
      nested_app=$candidate
      return 0
    fi
  done
  return 1
}
report_app_startup() {
  local candidate
  app_info >&2 || true
  for candidate in "app_$app" "addon_$app"; do
    docker exec "$name" docker inspect --format '{{.Name}} {{.State.Status}} exit={{.State.ExitCode}}' "$candidate" 2>/dev/null || true
    # Keep logs restricted to bounded startup exceptions in the synthetic
    # app. Do not dump environment, configuration, or credentials.
    docker exec "$name" docker logs --tail 35 "$candidate" 2>&1 |
      grep -Ei 'Traceback|[.]py", line |[[:alpha:]]+Error:|Application startup|[[:space:]](not found|permission denied)|no such file|exec format error|Private Beta 10 rehearsal refused|Private Desktop Beta|Fictional Desktop startup error' |
      grep -Eiv 'key=|authorization|cookie|secret|password|token' >&2 || true
  done
}
require_portal_home() {
  if ! wait_for 25 portal_home_ready; then
    echo 'The expected Portal app did not create its private data directory.' >&2
    report_app_startup
    return 1
  fi
}
require_app_state() {
  local revision=$1 snapshot
  snapshot="$(app_info)"
  if ! jq -e --arg app "$app" --arg version "$revision" \
    '.slug == $app and .version == $version and .state == "started"' <<<"$snapshot" >/dev/null; then
    printf 'Expected running app %s, observed: %s\n' "$revision" "$snapshot" >&2
    return 1
  fi
}
if [[ $fresh_profile != --existing-desktop ]]; then
require_portal_home
cold="$(
  docker exec "$name" docker exec --user 10001:10001 "$nested_app" sh -ec '
    f=/data/ltm2-private-home/ci-supervisor-fixture
    test ! -e "$f"
    printf "%s\n" "fictional beta app data only" > "$f"
    sha256sum "$f"
  '
)"
require_app_state 0.1.4
echo 'Installed Portal 0.1.4 started and wrote its fictional canary.'
if [[ -n $normal ]]; then
  ha apps stop "$app"
elif [[ $fresh_profile == --existing-portal ]]; then
  portal_config_mount() {
    docker exec "$name" docker inspect --format '{{range .Mounts}}{{if and (eq .Destination "/config") (eq .Type "bind")}}{{.Source}}{{end}}{{end}}' "$nested_app"
  }
  original_portal_config="$(portal_config_mount)"
  [[ ${original_portal_config##*/} == "$app" ]]
  python3 tests/integration/haos_supervisor_portal_passkey.py "$name" "$nested_app" "$temp" --existing-portal
  ha apps stop "$app"
  portal_legacy_digest() {
    docker exec "$name" bash -euo pipefail -c '
      cd "$1/public-beta/fictional-login-v1"
      test -f portal.sqlite3
      test -z "$(find . -mindepth 1 ! -type f -print -quit)"
      find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum
      test ! -e "$1/ltm-deployment/portal-accounts/account-store.sqlite3"
    ' bash "$original_portal_config"
  }
  legacy_before="$(portal_legacy_digest)"
  # A separate runner-owned cold copy is read-only to the checker; no database
  # or credential contents are printed or carried to a different account.
  mkdir -p "$temp/portal-before/public-beta"
  docker cp "$name:$original_portal_config/public-beta/fictional-login-v1" "$temp/portal-before/public-beta/"
  verdict="$(PYTHONPATH=. python3 - "$temp/portal-before" <<'PY'
import json
from pathlib import Path
import sys
from portal.haos_passkey_upgrade_check import check_fictional_portal_upgrade

print(json.dumps(check_fictional_portal_upgrade(Path(sys.argv[1]))))
PY
)"
  jq -e '.status == "legacy_key_not_paired" and .legacy_key_present and (.paired_key_present | not) and (.previous_start_link_verified | not)' <<<"$verdict" >/dev/null
  echo 'Stopped Portal copy: the existing 0.1.4 passkey belongs only to the legacy preview.'
else
python3 tests/integration/haos_supervisor_portal_passkey.py "$name" "$nested_app" "$temp" $fresh_profile &
passkey_browser=$!
if ! wait_for 80 test -f "$temp/passkey-before"; then
  echo 'Could not register the virtual passkey and take the fictional card in the old app.' >&2
  exit 1
fi
echo 'Chromium registered one virtual passkey in the old installed Portal and took a fictional card.'
portal_data=
portal_config=
if [[ -n $paired_full ]]; then
  portal_data="$(docker exec "$name" docker inspect --format     '{{range .Mounts}}{{if and (eq .Destination "/data") (eq .Type "bind")}}{{.Source}}{{end}}{{end}}' "$nested_app")"
  portal_config="$(docker exec "$name" docker inspect --format     '{{range .Mounts}}{{if and (eq .Destination "/config") (eq .Type "bind")}}{{.Source}}{{end}}{{end}}' "$nested_app")"
fi
ha apps stop "$app"
echo 'Stopped the installed app; preparing the replacement Store sources.'
fi
fi
if [[ -z $paired_full && $fresh_profile != --existing-desktop ]]; then
replace_store_source "$stage" config.json
if ! wait_for 45 update_visible 0.1.4; then
  echo 'The local Store did not offer the exact staged Portal update.' >&2
  app_info >&2 || true
  exit 1
fi
printf 'Local Store offers %s as an in-place update.\n' "$wanted"
ha apps update "$app"
ha apps start "$app"
require_portal_home
require_app_state "$wanted"
[[ $(docker exec "$name" docker exec --user 10001:10001 "$nested_app" sha256sum /data/ltm2-private-home/ci-supervisor-fixture) == "$cold" ]]
printf 'Supervisor updated %s to %s in place; fictional app file unchanged. Local developer Store only.\n' "$app" "$wanted"
if [[ $fresh_profile == --existing-portal ]]; then
  portal_health() {
    timeout 10 docker exec "$name" docker exec --user 10001:10001 "$nested_app" python3 -c '
import json
from urllib.request import urlopen
with urlopen("http://127.0.0.1:8099/health",timeout=2) as reply:
    value=json.load(reply)
assert value["status"]=="ok" and value["synthetic_only"] is True
'
  }
  wait_for 25 portal_health || { report_app_startup; exit 1; }
  observed_portal_config="$(portal_config_mount)"
  observed_legacy="$(portal_legacy_digest)"
  [[ $observed_portal_config == "$original_portal_config" && $observed_legacy == "$legacy_before" ]]
  ha apps restart "$app"
  require_portal_home
  require_app_state "$wanted"
  wait_for 25 portal_health || { report_app_startup; exit 1; }
  observed_portal_config="$(portal_config_mount)"
  observed_legacy="$(portal_legacy_digest)"
  [[ $observed_portal_config == "$original_portal_config" && $observed_legacy == "$legacy_before" ]]
  [[ $(docker exec "$name" docker exec --user 10001:10001 "$nested_app" sha256sum /data/ltm2-private-home/ci-supervisor-fixture) == "$cold" ]]
  echo 'Normal Portal 0.1.6 upgraded and restarted on the same fictional 0.1.4 app identity and volumes. Legacy passkey files preserved; no paired credential, paired login, card journey or release was tested.'
  exit 0
fi
if [[ -z $normal ]]; then
printf '%s\n' "$nested_app" > "$temp/start-after.tmp"
mv -- "$temp/start-after.tmp" "$temp/start-after"
if [[ -n $fresh_profile ]]; then
  wait_for 80 test -f "$temp/passkey-updated"
  ha apps restart "$app"
  require_portal_home
  require_app_state "$wanted"
  [[ $(docker exec "$name" docker exec --user 10001:10001 "$nested_app" sha256sum /data/ltm2-private-home/ci-supervisor-fixture) == "$cold" ]]
  printf '%s\n' "$nested_app" > "$temp/start-restart.tmp"
  mv -- "$temp/start-restart.tmp" "$temp/start-restart"
fi
if [[ -n $passkey_browser ]]; then
  wait "$passkey_browser"
  passkey_browser=
fi
fi
fi

# Continue in the same disposable Supervisor. Prove the exact Desktop package
# update cannot open or change the legacy profile before approved rollback proof.

# Make the temporary authorization key on the outer runner only. The
# staged image receives the public half; neither app volume gets the key.
if [[ -n $normal ]]; then
  desktop_stage="$temp/normal-desktop/distrikt"
  [[ -f "$desktop_stage/normal_private_beta.py" && ! -e "$desktop_stage/paired-existing-fictional-profile" ]]
  [[ $(cat "$desktop_stage/source-commit.txt") == "$first_revision" ]]
elif [[ $fresh_profile == --existing-desktop ]]; then
  desktop_root="$temp/desktop-candidate"
  desktop_stage="$(
    umask 022
    python3 -m scripts.stage_private_haos_beta10_upgrade --private-fictional --paired-connection --paired-existing-profile \
      --commit "$(git rev-parse HEAD)" --output "$desktop_root"
  )/distrikt"
  [[ -f "$desktop_stage/paired-existing-fictional-profile" && ! -e "$desktop_stage/fresh-fictional-profile" ]]
  [[ $(cat "$desktop_stage/source-commit.txt") == "$(git rev-parse HEAD)" ]]
  grep -Fx '  8788/tcp: null' "$desktop_stage/config.yaml" >/dev/null
elif [[ -z $fresh_profile ]]; then
restart_public="$(python3 - "$temp/restart-signing.key" <<'PYKEY'
from pathlib import Path
import sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
key = Ed25519PrivateKey.generate()
with Path(sys.argv[1]).open("xb") as file:
    file.write(key.private_bytes_raw())
print(key.public_key().public_bytes_raw().hex())
PYKEY
)"
desktop_stage="$(
  umask 022
  python3 -m scripts.stage_private_haos_beta10_upgrade --private-fictional --paired-connection --supervisor-offline \
    --ci-restart "ci-$GITHUB_RUN_ID" "$restart_public" \
    --commit "$(git rev-parse HEAD)" --output "$temp/desktop-candidate"
)/distrikt"
[[ $(cat "$desktop_stage/source-commit.txt") == "$(git rev-parse HEAD)" ]]
[[ -f "$desktop_stage/supervisor-loopback-only" ]]
grep -Fx '  8788/tcp: null' "$desktop_stage/config.yaml" >/dev/null
if grep -Eq '^webui:|private_pc_browser:' "$desktop_stage/config.yaml"; then
  echo 'Unexpected LAN option in loopback-only Supervisor fixture.' >&2
  exit 1
fi
elif [[ -z $paired_full ]]; then
  stage_fresh_desktop
fi
slug=distrikt
app=local_distrikt_beta
wanted=2.0.0-beta.1
[[ -z $normal ]] || wanted=$normal_desktop_version
if ! wait_for 45 store_offers "$app" 1.16.0-beta.10; then
  echo 'The local Store did not offer the exact historical Desktop build.' >&2
  exit 1
fi
ha apps install "$app"
if [[ -n $fresh_profile ]]; then
  # The old test manifest supplies a default, not a saved setting. A Store
  # update replaces defaults. Save an explicit fictional password just like
  # the Configuration UI, before the update, in this disposable Supervisor.
  timeout 20 docker exec "$name" docker exec hassio_cli sh -ec '
    test -n "$SUPERVISOR_TOKEN"
    wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
      --header "Content-Type: application/json" \
      --post-data "$1" http://supervisor/addons/local_distrikt_beta/options
  ' sh '{"options":{"password":"ci-fictional-beta10-only","access_host":"homeassistant.local","drift_status":false}}' |
    jq -e '.result == "ok"' >/dev/null
  echo 'Saved the fictional Desktop password as a user option before update.'
fi
ha apps start "$app"
desktop_running() {
  local candidate
  for candidate in "app_$app" "addon_$app"; do
    if timeout 8 docker exec "$name" docker exec "$candidate" test -d /data/distrikt-beta 2>/dev/null; then
      nested_app=$candidate
      return 0
    fi
  done
  return 1
}
if ! wait_for 35 desktop_running; then
  echo 'The installed historical Desktop did not create its private data directory.' >&2
  report_app_startup
  exit 1
fi
require_app_state 1.16.0-beta.10
desktop_mount() {
  docker exec "$name" docker inspect --format \
    '{{range .Mounts}}{{if and (eq .Destination "/data") (eq .Type "bind")}}{{.Source}}{{end}}{{end}}' "$nested_app"
}
# Supervisor may remove the container at stop. Identify its actual bind
# while it is running; inspect only this app's data inside nested Docker.
desktop_volume="$(desktop_mount)"
legacy_image="$(docker exec "$name" docker inspect --format '{{.Image}}' "$nested_app")"
[[ $legacy_image =~ ^sha256:[0-9a-f]{64}$ ]]
case "$desktop_volume" in
  "/mnt/supervisor/apps/data/$app"|"/mnt/supervisor/addons/data/$app") ;;
  *) echo 'Unexpected Desktop data mount in the isolated Supervisor.' >&2; exit 1 ;;
esac
ha apps stop "$app"
desktop_digest() {
  docker exec "$name" bash -euo pipefail -c '
    path=$1/$2
    test -d "$path" && test ! -L "$path"
    cd "$path"
    test -z "$(find . -type l -print -quit)"
    test -n "$(find . -type f -name "*.sqlite3" -print -quit)"
    find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d " " -f 1
  ' bash "$desktop_volume" "${1:-distrikt-beta}"
}
desktop_before="$(desktop_digest)"
if [[ -n $normal || $fresh_profile == --existing-desktop ]]; then
  existing_inode="$(docker exec "$name" stat -c '%d:%i' "$desktop_volume/distrikt-beta")"
fi
echo 'Installed Desktop Beta 10 started; captured the stopped fictional profile digest.'
if [[ -z $normal && -n $fresh_profile && $fresh_profile != --existing-desktop ]]; then
  # The separate Stable app's synthetic sibling path must stay untouched.
  stable_canary="${desktop_volume%/*}/local_distrikt/distrikt/ci-stable-canary"
  docker exec "$name" bash -euc '
    test ! -e "${1%/distrikt/*}"
    mkdir -p -- "${1%/*}"
    printf "%s\n" "isolated fictional Stable" > "$1"
  ' bash "$stable_canary"
  stable_before="$(docker exec "$name" sha256sum "$stable_canary")"
  if [[ -n $paired_full ]]; then
    paired_witness_install_inputs "$name" "$fixture" "$desktop_volume" "$portal_data" "$portal_config"
    slug=ltm_portal_fixture_preview
    app=local_$slug
    wanted="$(jq -er .version "$stage/config.json")"
    replace_store_source "$stage" config.json
    wait_for 45 update_visible 0.1.4
    ha apps update "$app"
    ha apps start "$app"
    require_portal_home
    require_app_state "$wanted"
    [[ $(docker exec "$name" docker exec --user 10001:10001 "$nested_app" sha256sum /data/ltm2-private-home/ci-supervisor-fixture) == "$cold" ]]
    portal_container=$nested_app
    slug=distrikt
    app=local_distrikt_beta
    wanted=2.0.0-beta.1
  fi
  replace_store_source "$desktop_stage" config.yaml
  wait_for 45 update_visible 1.16.0-beta.10
  ha apps update "$app"
  ha apps start "$app"
  desktop_fresh_ready() {
    desktop_running && docker exec "$name" docker exec --user 10002:10002 "$nested_app" \
      test -f /data/ltm-2.0-beta-fictional/profile.json
  }
  if [[ -n $paired_full ]]; then
    wait_for 45 desktop_fresh_ready || { report_app_startup; exit 1; }
    require_app_state "$wanted"
    [[ $(desktop_mount) == "$desktop_volume" && $(desktop_digest) == "$desktop_before" ]]
    signal_pair() {
      local phase=$1
      printf '%s\n%s\n' "$portal_container" "$nested_app" > "$temp/start-$phase.tmp"
      mv -- "$temp/start-$phase.tmp" "$temp/start-$phase"
    }
    signal_pair after
    claimed_or_browser_stopped() {
      [[ -f $temp/pair-claimed ]] || ! kill -0 "$passkey_browser" 2>/dev/null
    }
    if ! wait_for 120 claimed_or_browser_stopped || [[ ! -f $temp/pair-claimed ]]; then
      report_app_startup
      exit 1
    fi
    ha apps restart "$app"
    wait_for 45 desktop_fresh_ready || { report_app_startup; exit 1; }
    require_app_state "$wanted"
    [[ $(desktop_mount) == "$desktop_volume" ]]
    desktop_container=$nested_app
    app=local_ltm_portal_fixture_preview
    ha apps restart "$app"
    require_portal_home
    require_app_state 0.1.6
    [[ $(docker exec "$name" docker exec --user 10001:10001 "$nested_app" sha256sum /data/ltm2-private-home/ci-supervisor-fixture) == "$cold" ]]
    portal_container=$nested_app
    app=local_distrikt_beta
    nested_app=$desktop_container
    signal_pair restart
    wait "$passkey_browser"
    passkey_browser=
    [[ $(desktop_digest) == "$desktop_before" && $(docker exec "$name" sha256sum "$stable_canary") == "$stable_before" ]]
    echo 'Existing login and active fictional card survived both Supervisor restarts; Desktop then confirmed return. Historical Beta10 and the fictional Stable canary were unchanged.'
    exit 0
  fi
  for phase in upgraded restarted; do
    echo "Waiting for initialized Desktop 2.0 fictional profile: $phase"
    if ! wait_for 45 desktop_fresh_ready; then
      echo "Supervisor Desktop did not create its new profile: $phase" >&2
      report_app_startup
      exit 1
    fi
    require_app_state 2.0.0-beta.1
    if [[ $(desktop_mount) != "$desktop_volume" || $(desktop_digest) != "$desktop_before" ]]; then
      echo "Desktop data mount or historical Beta10 digest differed: $phase" >&2
      exit 1
    fi
    echo "Starting authenticated Chromium Desktop check: $phase"
    python3 tests/integration/haos_supervisor_desktop_browser.py "$name" "$nested_app" "$phase" "$temp"
    if [[ $phase == upgraded ]]; then ha apps restart "$app"; fi
  done
  [[ $(desktop_digest) == "$desktop_before" && $(docker exec "$name" sha256sum "$stable_canary") == "$stable_before" ]]
  echo 'Verified the exact ordinary fictional Desktop package after Supervisor upgrade and restart; historical Beta 10 profile and separate fictional Stable canary unchanged.'
  exit 0
fi

# Rehearse rollback before requesting the update: Supervisor may prune the
# old image during update. The old image sees only copies, never the active
# data mount, and has no network or access to the Supervisor API.
rollback_dir="$(docker exec "$name" mktemp -d /mnt/supervisor/ltm-desktop-rollback.XXXXXXXX)"
[[ $rollback_dir =~ ^/mnt/supervisor/ltm-desktop-rollback[.][a-zA-Z0-9]{8}$ ]]
docker cp tests/integration/haos_supervisor_desktop_rollback.py "$name:$rollback_dir/rehearse.py"
docker exec "$name" bash -euo pipefail -c '
  umask 077
  source=$1/distrikt-beta
  case_dir=$2
  [[ -d $source && ! -L $source && -d $case_dir && ! -L $case_dir ]]
  [[ -z $(find "$source" ! -type d ! -type f -print -quit) ]]
  cp -a -- "$source" "$case_dir/cold"
  cp -a -- "$case_dir/cold" "$case_dir/working"
  cp -a -- "$case_dir/cold" "$case_dir/reopened"
' bash "$desktop_volume" "$rollback_dir"
docker exec "$name" docker run --rm --network none --cap-drop ALL \
  --security-opt no-new-privileges --entrypoint python3 \
  --env PYTHONPATH=/opt/distrikt/app --env PYTHONDONTWRITEBYTECODE=1 \
  --mount "type=bind,src=$rollback_dir,dst=/rehearsal" "$legacy_image" \
  -B /rehearsal/rehearse.py /rehearsal
[[ $(desktop_digest) == "$desktop_before" ]]
echo 'Verified the historical rollback on isolated copies; the installed fictional profile was not changed.'

replace_store_source "$desktop_stage" config.yaml
if ! wait_for 45 update_visible 1.16.0-beta.10; then
  echo 'The local Store did not offer the exact staged Desktop update.' >&2
  app_info >&2 || true
  exit 1
fi
ha apps update "$app"
app_info | jq -e --arg version "$wanted" '.version == $version' >/dev/null
if [[ -n $normal || $fresh_profile == --existing-desktop ]]; then
  # Enable normal paired startup but leave the app port unmapped.
  initial_opts='{"options":{"password":"ci-fictional-beta10-only","access_host":"homeassistant.local","drift_status":false,"congregation_peer_transport":true,"private_pc_browser":false}}'
  if [[ -n $normal ]]; then
    initial_opts="$(jq -c '.options.operator_fictional_beta10_import = false' <<< "$initial_opts")"
  fi
  timeout 20 docker exec "$name" docker exec hassio_cli sh -ec '
    test -n "$SUPERVISOR_TOKEN"
    wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
      --header "Content-Type: application/json" \
      --post-data "$1" http://supervisor/addons/local_distrikt_beta/options
  ' sh "$(if [[ ${LTM_CI_LEGACY_MAIL_MIGRATION:-} == 1 ]]; then
            legacy_mail_options <<< "$initial_opts"
          else printf '%s' "$initial_opts"; fi)" |
    jq -e '.result == "ok"' >/dev/null
fi
# A refused start is required here; don't equate a failed start or any arbitrary
# exit with the explicit application gate, and don't create a proof here.
ha apps start "$app" || echo 'Supervisor reported that Desktop did not start.'
desktop_blocked() {
  local candidate line='Private Beta 10 rehearsal refused; no live upgrade is enabled.'
  [[ -z $normal ]] || line='Private Desktop Beta refused: no approved fictional profile. Preserve the old Beta 10 data before preparing the operator import.'
  for candidate in "app_$app" "addon_$app"; do
    if [[ $(docker exec "$name" docker inspect --format '{{.State.Status}} {{.State.ExitCode}}' "$candidate" 2>/dev/null) == 'exited 1' ]] &&
      docker exec "$name" docker logs "$candidate" 2>&1 | grep -Fx "$line" >/dev/null; then
      nested_app=$candidate
      return 0
    fi
  done
  return 1
}
if ! wait_for 25 desktop_blocked; then
  echo 'Did not observe the explicit Desktop upgrade gate refusal.' >&2
  report_app_startup
  exit 1
fi
[[ $(desktop_mount) == "$desktop_volume" ]]
[[ $(desktop_digest) == "$desktop_before" ]]
echo "Supervisor updated Desktop to $wanted; launch refused without verified rollback proof and prior fictional profile bytes were unchanged."


# Normal builds exercise the owner-facing import, not the rehearsal receipt.
revision="$(git rev-parse HEAD)"
if [[ -n $normal ]]; then
  backup_sha="$(docker exec "$name" sh -ec '
    set -eu
    umask 077
    test ! -e "$1/operator-beta10-records.zip"
    test ! -e "$1/fictional-beta10-proof.json"
    cp -- "$2/app-backup.zip" "$1/operator-beta10-records.zip"
    chmod 600 "$1/operator-beta10-records.zip"
    sha256sum "$1/operator-beta10-records.zip" | cut -d " " -f 1
  ' sh "$desktop_volume" "$rollback_dir")"
  [[ $backup_sha =~ ^[a-f0-9]{64}$ ]]
  opts="$(jq -cn --arg hash "$backup_sha" '{options:{password:"ci-fictional-beta10-only",
    access_host:"homeassistant.local", drift_status:false, congregation_peer_transport:true,
    private_pc_browser:false, operator_fictional_beta10_import:true, operator_beta10_record_sha256:$hash}}')"
  if [[ ${LTM_CI_LEGACY_MAIL_MIGRATION:-} == 1 ]]; then
    opts="$(legacy_mail_options <<< "$opts")"
  fi
  timeout 20 docker exec "$name" docker exec hassio_cli sh -ec '
      test -n "$SUPERVISOR_TOKEN"
      wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
        --header "Content-Type: application/json" \
        --post-data "$1" http://supervisor/addons/local_distrikt_beta/options
    ' sh "$opts" | jq -e '.result == "ok"' >/dev/null
  [[ $(desktop_digest) == "$desktop_before" ]]
else
  # The negative start has already been verified. Re-run the normal start after
  # handing it the verified receipt for a byte-identical fresh fictional copy.
  candidate_image="$(docker exec "$name" docker inspect --format '{{.Image}}' "$nested_app")"
  [[ $candidate_image =~ ^sha256:[0-9a-f]{64}$ ]]
  prepare_variant=--prepare
  if [[ -n $normal || $fresh_profile == --existing-desktop ]]; then
    prepare_variant=--prepare-existing

  fi
  revision="$(git rev-parse HEAD)"
  # The exact candidate defaults to UID 10002. Only this offline evidence
  # helper runs as root; the Supervisor starts the unchanged non-root app.
  docker exec "$name" docker run --rm --network none --user 0:0 --cap-drop ALL \
    --cap-add CHOWN --cap-add FOWNER --cap-add DAC_OVERRIDE \
    --security-opt no-new-privileges --entrypoint python3 \
    --mount "type=bind,src=$rollback_dir,dst=/rehearsal,readonly" \
    --mount "type=bind,src=$desktop_volume,dst=/fixture-data" "$candidate_image" \
    -B /rehearsal/rehearse.py "$prepare_variant" /rehearsal /fixture-data "$revision"
  [[ $(desktop_digest) == "$desktop_before" ]]
  if [[ -z $normal && $fresh_profile != --existing-desktop ]]; then
    [[ $(desktop_digest .ci-before-positive-start) == "$desktop_before" ]]
  fi
fi
ha apps start "$app"
if ! wait_for 35 desktop_running; then
  echo 'Desktop failed to start after verified fictional rollback preparation.' >&2
  docker exec "$name" bash -c '
    p=$1
    stat -c "Supervisor options: uid=%u mode=%a" "$p/options.json" || true
    if test -f "$p/fictional-beta10-proof.json"; then
      echo "Fictional receipt was not consumed."
    else
      echo "Fictional receipt no longer present."
    fi
  ' bash "$desktop_volume" >&2
  report_app_startup
  exit 1
fi
desktop_ping() {
  timeout 8 docker exec "$name" docker exec --user 10002:10002 "$nested_app" python3 -c '
import json
from urllib.request import urlopen
with urlopen("http://127.0.0.1:8788/api/ping", timeout=2) as reply:
    info = json.load(reply)
    import sys
    assert info["app"] == "Distrikt" and info["version"] == sys.argv[1]
' "$wanted" 2>/dev/null
}
if ! wait_for 25 desktop_ping; then
  echo 'The upgraded Desktop did not respond on its own loopback interface.' >&2
  report_app_startup
  exit 1
fi
require_app_state "$wanted"
if [[ ${LTM_F32_NO_NETWORK_MAIL:-} == 1 || ${LTM_CI_F71_MAIL_CAPTURE:-} == 1 ]]; then
  # A successful app ping alone must never be mistaken for an active sink.
  docker exec "$name" docker logs "$nested_app" 2>&1 | grep -Fx 'LTM-F32-MAIL-NO-NETWORK READY' >/dev/null
fi
if [[ -n $normal || $fresh_profile == --existing-desktop ]]; then
  login_profile=distrikt-beta
  [[ -z $normal ]] || login_profile=ltm-operator-beta10/workspace
  kept_access() {
    docker exec "$name" cmp -s "$desktop_volume/$login_profile/access.json" "$rollback_dir/cold/access.json" || return 1
    docker exec "$name" docker exec --user 10002:10002 --env PYTHONPATH=/opt/distrikt/app "$nested_app" python3 -c "
from pathlib import Path
from access import Access
if not Access(Path('/data/$login_profile')).verify('ci-fictional-beta10-only'):
    raise SystemExit(1)
"
  }
  desktop_profile_inode() {
    docker exec "$name" stat -c '%d:%i' "$desktop_volume/distrikt-beta"
  }
  desktop_existing_receipt() {
    if [[ -n $normal ]]; then
      docker exec "$name" sh -ec '
        test -s "$1/ltm-operator-beta10/operator-import.json"
        test ! -e "$1/fictional-beta10-proof.json"
        test ! -e "$1/ltm-deployment/paired-existing-profile.json"
      ' sh "$desktop_volume"
      [[ $(desktop_digest) == "$desktop_before" ]]
      return
    fi
    docker exec "$name" sh -ec '
      test -s "$1/ltm-deployment/paired-existing-profile.json"
      test -s "$1/distrikt-beta/.ltm-beta1-fictional-profile"
      test ! -e "$1/fictional-beta10-proof.json"
      test ! -e "$1/.ci-before-positive-start"
    ' sh "$desktop_volume"
  }
  [[ $(desktop_mount) == "$desktop_volume" && $(desktop_profile_inode) == "$existing_inode" ]]
  kept_access
  desktop_existing_receipt
  if [[ -n $normal ]]; then
    # Prepare the two normal role directories before passing a private
    # trust root. Neither public tunnel nor host port is enabled.
    portal_id=local_ltm_portal_fixture_preview
    timeout 20 docker exec "$name" docker exec hassio_cli sh -ec '
      test -n "$SUPERVISOR_TOKEN"
      wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
        --header "Content-Type: application/json" \
        --post-data "$1" http://supervisor/addons/local_ltm_portal_fixture_preview/options
    ' sh '{"options":{"congregation_peer_transport":true,"private_device_login":false,"public_beta_login":false,"paired_local_origin":true}}' |
      jq -e '.result == "ok"' >/dev/null
    ha apps restart "$portal_id"
    app=$portal_id
    require_portal_home
    normal_portal_ready() {
      local snapshot
      snapshot="$(app_info)" || return 1
      jq -e --arg app "$app" --arg version "$normal_portal_version"         '.slug == $app and .version == $version and .state == "started"' <<<"$snapshot" >/dev/null || return 1
      portal_home_ready || return 1
      timeout 8 docker exec "$name" docker exec --user 10001:10001 "$nested_app" python3 -c '
import json
from urllib.request import urlopen
with urlopen("http://127.0.0.1:8099/health",timeout=2) as reply:
    status=json.load(reply)
    assert reply.status==200 and status["status"]=="ok" and status["synthetic_only"] is True
' 2>/dev/null
    }
    # The private data directory survives restart and cannot show that the
    # new process is ready. Require a live health reply before verifying it.
    if ! wait_for 35 normal_portal_ready; then
      echo 'Normal Portal did not become healthy after the Supervisor restart.' >&2
      report_app_startup
      exit 1
    fi
    if [[ -n $active_upgrade ]]; then
      # Keep the original browser context alive through the verified update.
      # Only the fixture marker crosses this rendezvous, never the invitation.
      portal_before=$nested_app
      desktop_before_app=
      for candidate in "app_local_distrikt_beta" "addon_local_distrikt_beta"; do
        if [[ $(docker exec "$name" docker inspect --format '{{.State.Running}}' "$candidate" 2>/dev/null) == true ]]; then
          desktop_before_app=$candidate
          break
        fi
      done
      [[ -n $desktop_before_app ]]
      LTM_ACTIVE_BETA4_EXPECTED_VERSIONS="$successor_versions" LTM_ACTIVE_BETA4_SUCCESSOR="$revision" PYTHONPATH=.:distrikt/app \
        python3 tests/integration/haos_supervisor_normal_transport.py \
          "$name" "$first_revision" "$temp/normal-witness" "$backup_sha" "$fresh_profile" &
      passkey_browser=$!
      for ((deadline=SECONDS+360; SECONDS<deadline; )); do
        [[ ! -s "$temp/normal-witness/active-beta4-request" ]] || break
        kill -0 "$passkey_browser" 2>/dev/null || { wait "$passkey_browser"; exit 1; }
        sleep 1
      done
      [[ $(cat "$temp/normal-witness/active-beta4-request") == active-fictional-loan ]]
      active_beta4_cutover "$temp/successor-desktop/distrikt" \
        "$temp/successor-portal/ltm_portal_fixture_preview" "$desktop_before_app" "$portal_before" \
        tests/integration/haos_active_beta4_copy.sh "$successor_desktop_version" "$successor_portal_version"
      printf '%s\n' "$revision" > "$temp/normal-witness/upgrade-verified.tmp"
      mv -T -- "$temp/normal-witness/upgrade-verified.tmp" "$temp/normal-witness/active-beta4-complete"
      wait "$passkey_browser"
      passkey_browser=
    else
      PYTHONPATH=.:distrikt/app python3 tests/integration/haos_supervisor_normal_transport.py \
        "$name" "$revision" "$temp/normal-witness" "$backup_sha" "$fresh_profile"
      if [[ ${LTM_CI_F71_REVIEWED_TRANSFER:-} == 1 && ${LTM_CI_F71_REVIEW_PROBE:-} != 1 ]]; then
        test -f "$temp/normal-witness/f71-reviewed-transfer-result.json"
        install -m 0600 "$temp/normal-witness/f71-reviewed-transfer-result.json"           "${RUNNER_TEMP:?}/f71-reviewed-transfer-result.json"
      fi
    fi
    desktop_existing_receipt
    if [[ -n $active_upgrade ]]; then
      (cd "$temp/normal-packages" && sha256sum         "LTM-Desktop-$successor_desktop_version-HAOS.tar.gz" "LTM-Portal-$successor_portal_version-HAOS.tar.gz")
      exit 0
    fi
    # Retain exactly the two reviewed archives, never the temporary installation.
    if [[ $subject == '[supervisor-ci] normal-journey f31-first-pairing desktop-witness portal-inputs beta6-handoff' &&
          ${LTM_CI_JOURNEY:-} == primary ]]; then
      destination="${RUNNER_TEMP:?}/ltm6-checked-pair"
      mkdir -m 700 "$destination"
      for item in LTM-Desktop-2.0.0-beta.6-HAOS.tar.gz LTM-Portal-0.1.11-HAOS.tar.gz haos-build-handoff.json; do
        install -m 0600 "$temp/normal-packages/$item" "$destination/$item"
        cmp "$temp/normal-packages/$item" "$destination/$item"
      done
    fi
    # Record the exact successfully rehearsed normal archives, no publication.
    (cd "$temp/normal-packages" && sha256sum "LTM-Desktop-$normal_desktop_version-HAOS.tar.gz" "LTM-Portal-$normal_portal_version-HAOS.tar.gz")
    exit 0
  fi
  ha apps restart "$app"
  wait_for 35 desktop_running && wait_for 25 desktop_ping || { report_app_startup; exit 1; }
  require_app_state "$wanted"
  [[ $(desktop_mount) == "$desktop_volume" && $(desktop_profile_inode) == "$existing_inode" ]]
  kept_access
  desktop_existing_receipt
  echo 'Normal Desktop upgraded and restarted on the same fictional Beta 10 volume and profile. Verified prior access bytes and separate backup/restore. Portal, pairing, card journey and release were not tested.'
  exit 0
fi
docker exec "$name" bash -ec '
  test ! -e "$1/fictional-beta10-proof.json"
  cmp -s "$1/distrikt-beta/access.json" "$1/.ci-before-positive-start/access.json"
' bash "$desktop_volume"
[[ $(desktop_digest .ci-before-positive-start) == "$desktop_before" ]]
desktop_container=$nested_app
app=local_ltm_portal_fixture_preview
require_app_state 0.1.6
require_portal_home
portal_container=$nested_app
echo 'Both upgraded apps are running in the same Supervisor; Desktop consumed verified fictional rollback evidence and kept the existing access file.'

# Establish the installed network boundary before provisioning any certificate
# or witness. Read only the nested containers' built-in Supervisor network.
# Do not install DNS overrides or expose a test port on the outer runner.
for candidate in "$desktop_container" "$portal_container"; do
  docker exec "$name" docker inspect --format '{{json .NetworkSettings.Ports}}' "$candidate" |
    jq -e '((. // {}) | [.[] | select(. != null)] | length) == 0' >/dev/null
done
installed_identity() {
  docker exec "$name" docker inspect --format '{{.Config.Hostname}} {{with index .NetworkSettings.Networks "hassio"}}{{.IPAddress}}{{end}}' "$1"
}
read -r desktop_name desktop_ip <<<"$(installed_identity "$desktop_container")"
read -r portal_name portal_ip <<<"$(installed_identity "$portal_container")"
[[ $desktop_ip != "$portal_ip" ]]
verify_unprovisioned_peer() {
  local container=$1 uid=$2 target=$3 expected=$4
  timeout 12 docker exec -i "$name" docker exec -i --user "$uid:$uid" "$container" \
    python3 - "$target" "$expected" <<'PYNET'
import ipaddress
import re
import socket
import sys

name, expected = sys.argv[1:]
assert re.fullmatch(r"local-[a-z0-9-]+", name), "Not a local Supervisor app alias"
assert ipaddress.IPv4Address(expected) in ipaddress.IPv4Network("172.30.32.0/23")
found = {row[4][0] for row in socket.getaddrinfo(name, 9243, socket.AF_INET, socket.SOCK_STREAM)}
assert found == {expected}, "Supervisor did not resolve the exact installed peer"
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as peer:
    peer.settimeout(2)
    result = peer.connect_ex((expected, 9243))
assert result != 0, "A peer listener was accessible before controlled fictional provisioning"
print(f"Verified the local Supervisor alias {name}; no peer listener is accessible.")
PYNET
}
verify_unprovisioned_peer "$desktop_container" 10002 "$portal_name" "$portal_ip"
verify_unprovisioned_peer "$portal_container" 10001 "$desktop_name" "$desktop_ip"
echo 'Both installed apps resolve each other on the isolated Supervisor network without host ports. No trust was provisioned and no sync was attempted.'

# Use the installed package's actual mutual TLS implementation and the fixed
# developer Store identities established above. Scope the alias selection to
# these disposable test processes: no app launch, DNS or live settings change.
# Capsules use container /tmp, not either installed app's existing data.
[[ $portal_name == local-ltm-portal-fixture-preview && $desktop_name == local-distrikt-beta ]]
peer_script=$(cat <<'PYPEER'
import json
from pathlib import Path
import sys
from scripts import ltm2_haos_peer_bridge as bridge

assert bridge.CHANNEL_PORTAL == "local-ltm-portal-fixture-preview"
assert bridge.CHANNEL_DESKTOP == "local-distrikt-beta"
role = sys.argv[1]
if role == "prepare":
    root = Path("/fixture")
    portal, desktop = root / "portal", root / "desktop"
    portal.mkdir(mode=0o700)
    desktop.mkdir(mode=0o700)
    bridge.prepare(portal, desktop, channel=True)
    bridge.prepare_journal(desktop, channel=True)
else:
    capsule = Path("/tmp/ltm-supervisor-peer")
    if role == "portal":
        result = bridge.portal_once(capsule, bound=True, channel=True,
                                    on_ready=lambda: print("peer_listening", flush=True))
        assert result["portal_domain_writes"] is False
    elif role == "desktop":
        result = bridge.desktop_once(capsule, "hello", durable=True, bound=True, channel=True)
    else:
        raise SystemExit(64)
    assert result["profile"] == bridge.CHANNEL_PROFILE and result["status"] == 503
    print(json.dumps({"digest": result["digest"], "status": result["status"]}), flush=True)
PYPEER
)
peer_root="$(docker exec "$name" mktemp -d /mnt/supervisor/ltm-peer-ci.XXXXXXXX)"
[[ $peer_root =~ ^/mnt/supervisor/ltm-peer-ci[.][a-zA-Z0-9]{8}$ ]]
docker exec "$name" docker run --rm --network none --user 0:0 --cap-drop ALL \
  --security-opt no-new-privileges --entrypoint python3 \
  --mount "type=bind,src=$peer_root,dst=/fixture" "$candidate_image" -B -c "$peer_script" prepare
copy_peer_capsule() {
  local role=$1 container=$2 uid=$3
  docker exec "$name" tar -C "$peer_root/$role" -cf - . |
    docker exec -i "$name" docker exec -i --user "$uid:$uid" "$container" sh -ec '
      umask 077
      mkdir -m 700 /tmp/ltm-supervisor-peer
      tar --no-same-owner -xf - -C /tmp/ltm-supervisor-peer
    '
}
copy_peer_capsule portal "$portal_container" 10001
copy_peer_capsule desktop "$desktop_container" 10002

peer_listening() { grep -Fxq 'peer_listening' "$temp/portal-peer.log"; }
timeout 30 docker exec "$name" docker exec --user 10001:10001 "$portal_container" \
  python3 -B -c "$peer_script" portal >"$temp/portal-peer.log" 2>&1 &
peer_pid=$!
if ! wait_for 10 peer_listening; then
  echo 'The installed Portal did not open the isolated authenticated contact listener.' >&2
  wait "$peer_pid" || true
  grep -Ei 'Traceback|[.]py", line |[[:alpha:]]+Error:' "$temp/portal-peer.log" >&2 || true
  exit 1
fi
timeout 15 docker exec "$name" docker exec --user 10002:10002 "$desktop_container" \
  python3 -B -c "$peer_script" desktop >"$temp/desktop-peer.log"
wait "$peer_pid"
portal_contact="$(tail -n1 "$temp/portal-peer.log")"
desktop_contact="$(tail -n1 "$temp/desktop-peer.log")"
jq -en --argjson portal "$portal_contact" --argjson desktop "$desktop_contact" \
  '$portal == $desktop and $portal.status == 503 and ($portal.digest | test("^[0-9a-f]{64}$"))' >/dev/null
verify_unprovisioned_peer "$desktop_container" 10002 "$portal_name" "$portal_ip"
echo 'Installed apps completed one authenticated fictional HELLO. Portal returned QUARANTINED, wrote no domain data and closed the listener; no sync was enabled.'

# Reuse the exact Supervisor-built images for the full card cycle. The
# round-trip harness runs on a separate internal network with its own witness,
# no Supervisor ports and no access to the upgraded app data. Keep image bytes
# on this ephemeral runner, never publish or upload an artifact.
portal_image="$(docker exec "$name" docker inspect --format '{{.Image}}' "$portal_container")"
desktop_image="$(docker exec "$name" docker inspect --format '{{.Image}}' "$desktop_container")"
[[ $portal_image =~ ^sha256:[0-9a-f]{64}$ && $desktop_image == "$candidate_image" ]]
portal_copy="$name-portal:rehearsal"
desktop_copy="$name-desktop:rehearsal"
docker exec "$name" docker image tag "$portal_image" "$portal_copy"
docker exec "$name" docker image tag "$desktop_image" "$desktop_copy"
timeout 180 docker exec "$name" docker image save "$portal_copy" "$desktop_copy" | timeout 180 docker image load
verify_image_copy() {
  local role=$1 copied=$2 expected=$3 loaded label inner outer format projection source_runtime copied_runtime
  loaded="$(docker image inspect --format '{{.Id}}' "$copied")"
  label="$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$copied")"
  printf '%s image: Supervisor=%s local=%s source=%s\n' "$role" "$expected" "$loaded" "$label"
  # An engine ID may name an index or a platform image. Compare the platform,
  # ordered content-addressed filesystem layers and OCI runtime fields.
  format='{"os":{{json .Os}},"arch":{{json .Architecture}},"variant":{{json .Variant}},"rootfs":{{json .RootFS}},"config":{{json .Config}}}'
  inner="$(docker exec "$name" docker image inspect --format "$format" "$expected" | jq -cS .)"
  outer="$(docker image inspect --format "$format" "$copied" | jq -cS .)"
  # Docker's inspect schema adds compatibility metadata that isn't in the
  # execution spec. Compare the OCI fields explicitly, normalizing empty
  # optional maps/lists; also compare the Docker healthcheck and shell.
  projection='.config |= {User:(.User//""), Env:(.Env//[]), Entrypoint:(.Entrypoint//[]),
    Cmd:(.Cmd//[]), WorkingDir:(.WorkingDir//""), ExposedPorts:(.ExposedPorts//{}),
    Volumes:(.Volumes//{}), StopSignal:(.StopSignal//""), Shell:(.Shell//[]),
    Healthcheck, revision:.Labels["org.opencontainers.image.revision"]}'
  source_runtime="$(jq -ceS "$projection" <<<"$inner")" || return 1
  copied_runtime="$(jq -ceS "$projection" <<<"$outer")" || return 1
  if [[ $source_runtime != "$copied_runtime" || $label != "$revision" ]] ||
    ! jq -e '.os=="linux" and .arch=="amd64" and
      (.rootfs.Layers | type=="array" and length>0 and all(.[]; test("^sha256:[a-f0-9]{64}$")))' <<<"$inner" >/dev/null; then
    echo "The $role copy does not match the platform, exact layers, runtime config, and source revision." >&2
    jq -n --argjson source "$inner" --argjson copy "$outer" \
      '{platform: ([$source.os,$source.arch,$source.variant]==[$copy.os,$copy.arch,$copy.variant]),
        rootfs: ($source.rootfs==$copy.rootfs),
        differing_config_fields: ([($source.config|keys[]),($copy.config|keys[])]|unique|
          map(. as $key | select($source.config[$key]!=$copy.config[$key])))}' >&2
    return 1
  fi
  printf '%s platform, exact ordered layers, and runtime config match.\n' "$role"
}
verify_image_copy Portal "$portal_copy" "$portal_image"
verify_image_copy Desktop "$desktop_copy" "$desktop_image"
printf 'Running the independently witnessed card round trip on the two verified local copies.\n'
bash tests/integration/haos_installed_pair_roundtrip.sh "$portal_copy" "$desktop_copy" supervisor-local
echo 'The matching Supervisor-installed image contents passed the independently witnessed card round trip on a separate, internal network.'

# A one-shot upgrade receipt is not a normal restart credential. Measure
# today's product boundary instead of declaring the package restartable.
app=local_distrikt_beta
require_app_state 2.0.0-beta.1
ha apps stop "$app"
upgraded_before_restart="$(desktop_digest)"
ha apps start "$app" || echo 'Supervisor reported that Desktop did not restart.'
if ! wait_for 25 desktop_blocked; then
  echo 'Expected Desktop to deny restart without separately verified resume evidence.' >&2
  report_app_startup
  exit 1
fi
[[ $(desktop_mount) == "$desktop_volume" ]]
[[ $(desktop_digest) == "$upgraded_before_restart" ]]
[[ $(desktop_digest .ci-before-positive-start) == "$desktop_before" ]]
echo 'Desktop refused a later restart without fresh proof; the upgraded fictional profile and preserved original were unchanged.'

# Verify a signed restart decision with the exact installed image and
# disposable read-only copies. This does not start the Supervisor app.
restart_work="$(docker exec "$name" mktemp -d /mnt/supervisor/ltm-restart-ci.XXXXXXXX)"
[[ $restart_work =~ ^/mnt/supervisor/ltm-restart-ci[.][a-zA-Z0-9]{8}$ ]]
docker exec "$name" bash -euo pipefail -c '
  volume=$1
  work=$2
  install -d -m 755 "$work/tools"
  cp -a -- "$volume/distrikt-beta" "$work/current"
  cp -a -- "$volume/.ci-before-positive-start" "$work/prior"
  # Give this read-only test copy its own generation when the real profile
  # content is unchanged after an empty start. Do not edit the installed data.
  (umask 077; printf "%s\n" "CI snapshot generation 2" > "$work/current/.ci-fixture-generation")
  for profile in "$work/current" "$work/prior"; do
    test -z "$(find "$profile" ! -type f ! -type d -print -quit)"
    chown -R 10002:10002 "$profile"
  done
' bash "$desktop_volume" "$restart_work"
for fixture in haos_cold_restart_proof.py haos_supervisor_desktop_rollback.py; do
  docker cp "tests/integration/$fixture" "$name:$restart_work/tools/$fixture"
done
read_restart_inventory() {
  local snapshot=$1
  [[ $snapshot == current || $snapshot == prior || $snapshot == native ]]
  docker exec "$name" docker run --rm --network none --read-only --cap-drop ALL --user 10002:10002 \
    --security-opt no-new-privileges --entrypoint python3 \
    --mount "type=bind,src=$restart_work/tools,dst=/fixture-tools,readonly" \
    --mount "type=bind,src=$restart_work/$snapshot,dst=/fixture-profile,readonly" "$candidate_image" \
    -B -c 'import json, sys; from pathlib import Path
sys.path.insert(0, "/fixture-tools")
from haos_supervisor_desktop_rollback import inventory
print(json.dumps(inventory(Path("/fixture-profile"))))' >"$temp/restart-inventory-$snapshot.json"
}
read_restart_inventory prior
read_restart_inventory current
PYTHONPATH="$PWD:$PWD/tests/integration" python3 -P tests/integration/haos_supervisor_cold_restart.py \
  "$name" "$restart_work" "$candidate_image" "$revision" "ci-$GITHUB_RUN_ID" \
  "$temp/restart-inventory-current.json" "$temp/restart-inventory-prior.json"
[[ $(desktop_digest) == "$upgraded_before_restart" ]]
[[ $(desktop_digest .ci-before-positive-start) == "$desktop_before" ]]

# Now exercise the normal services' own contact hooks, not an exec-launched
# listener. Trust is confined to separate fictional capsules inside each app's
# existing test volume, never the upgraded profile or Portal projection.
install_test_capsule() {
  local role=$1 container=$2 uid=$3 dest=$4
  case "$role:$uid:$dest" in
    portal:10001:/data/ltm2-private-home/ci-fictional-peer|desktop:10002:/data/ltm-desktop-peer-fictional-beta1) ;;
    *) return 64 ;;
  esac
  docker exec "$name" tar -C "$peer_root/$role" -cf - . |
    docker exec -i "$name" docker exec -i --user "$uid:$uid" "$container" sh -ec '
      umask 077
      test ! -e "$1" && test ! -L "$1"
      mkdir -m 700 "$1"
      tar --no-same-owner -xf - -C "$1"
    ' sh "$dest"
}
install_test_capsule portal "$portal_container" 10001 /data/ltm2-private-home/ci-fictional-peer
# The Desktop container is stopped. Copy only the allowlisted capsule into
# the already validated synthetic app volume; preserve its other files.
docker exec "$name" bash -euo pipefail -c '
  target=$1/ltm-desktop-peer-fictional-beta1
  [[ ! -e $target && ! -L $target ]]
  cp -a -- "$2/desktop" "$target"
  chown -R 10002:10002 "$target"
' bash "$desktop_volume" "$peer_root"
portal_registry_before="$(docker exec "$name" docker exec --user 10001:10001 "$portal_container" \
  sha256sum /data/ltm2-private-home/ci-fictional-peer/portal.sqlite3)"
app=local_ltm_portal_fixture_preview
ha apps restart "$app"
require_portal_home
require_app_state 0.1.6
portal_container=$nested_app
[[ $(docker exec "$name" docker exec --user 10001:10001 "$portal_container" sha256sum /data/ltm2-private-home/ci-supervisor-fixture) == "$cold" ]]
app=local_distrikt_beta

# Finally exercise a new Supervisor start of the actual CI app. Sign only
# the unmodified snapshot observed before this start, not a supplied hash.
# The separate read-only worker above used its own distinguished snapshot.
docker exec "$name" bash -euo pipefail -c '
  cp -a -- "$1/distrikt-beta" "$2/native"
' bash "$desktop_volume" "$restart_work"
# Reuse the inventory reader with an exact additional allowlisted snapshot.
read_restart_inventory native
ha apps start "$app"
restart_challenge() {
  local candidate
  for candidate in "app_$app" "addon_$app"; do
    [[ $(docker exec "$name" docker inspect --format '{{.Image}} {{.State.Running}} {{.Config.OpenStdin}}' "$candidate" 2>/dev/null) == "$candidate_image true true" ]] || continue
    challenge="$(docker exec "$name" docker logs "$candidate" 2>/dev/null |
      sed -n 's/^fictional_ci_restart_challenge \([a-f0-9]\{1,1024\}\)$/\1/p' | tail -n 1)"
    if [[ -n $challenge ]]; then nested_app=$candidate; return 0; fi
  done
  return 1
}
if ! wait_for 10 restart_challenge; then
  echo 'No fresh restart challenge from the Supervisor-started test app.' >&2
  report_app_startup
  exit 1
fi
# Attach only to this proven nested, disposable app. Docker's signal proxy
# stays off so a short attach cannot stop the Supervisor-managed process.
# The signed frame is never passed in command arguments or written to disk.
PYTHONPATH="$PWD:$PWD/tests/integration" python3 -P tests/integration/haos_supervisor_cold_restart.py \
  "$name" "$restart_work" "$candidate_image" "$revision" "ci-$GITHUB_RUN_ID" \
  "$temp/restart-inventory-native.json" "$temp/restart-inventory-prior.json" \
  "$temp/restart-signing.key" "$challenge" |
  {
    set +e
    timeout 4 docker exec -i "$name" docker attach --sig-proxy=false "$nested_app" >/dev/null
    attach_result=$?
    [[ $attach_result == 0 || $attach_result == 124 ]]
  }
if ! wait_for 15 desktop_ping; then
  echo 'The Desktop app did not return after its fresh independently authorized Supervisor start.' >&2
  report_app_startup
  exit 1
fi
require_app_state 2.0.0-beta.1
docker exec "$name" docker logs "$nested_app" 2>&1 | grep -Fxq 'fictional_ci_restart_authorized'
docker exec "$name" bash -ec 'cmp -s "$1/distrikt-beta/access.json" "$1/.ci-before-positive-start/access.json"' bash "$desktop_volume"
echo 'Actual Supervisor restart succeeded using fresh independent authorization; the existing fictional login file was retained.'

runtime_contact() {
  docker exec "$name" docker logs "$nested_app" 2>&1 |
    grep -Fx 'fictional_beta10_peer_contact_seen' >/dev/null
}
if ! wait_for 25 runtime_contact; then
  echo 'The actual Desktop runtime did not observe its authenticated Portal peer.' >&2
  report_app_startup
  exit 1
fi
[[ $(docker exec "$name" docker exec --user 10001:10001 "$portal_container" \
  sha256sum /data/ltm2-private-home/ci-fictional-peer/portal.sqlite3) == "$portal_registry_before" ]]
echo 'Normal Supervisor app lifecycles established authenticated fictional contact; Portal registry unchanged and no live synchronization enabled.'

# Both normal app lifecycles own their already-started worker; docker exec
# below only verifies readiness and relays the worker's bounded private frames.
for role in desktop portal; do
  if [[ $role == desktop ]]; then container=$nested_app; uid=10002; else container=$portal_container; uid=10001; fi
  if ! wait_for 20 docker exec "$name" docker exec --user "$uid:$uid" "$container" \
      test -S /tmp/ltm-ci-offer/control.sock; then
    echo "The Supervisor-owned fictional worker did not come up for $role." >&2
    exit 1
  fi
done
PYTHONPATH="$PWD:$PWD/tests/integration" python3 -P tests/integration/haos_supervisor_first_offer.py \
  coordinate "$name" "$nested_app" "$portal_container"
worker_finished() {
  docker exec "$name" docker logs "$1" 2>&1 | grep -Fx "Supervisor-owned fictional worker finished: $2" >/dev/null
}
wait_for 15 worker_finished "$nested_app" desktop
wait_for 15 worker_finished "$portal_container" portal
echo 'Both normal Supervisor app lifecycles owned their fictional synchronization workers.'
desktop_ping
require_app_state 2.0.0-beta.1
