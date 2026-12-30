#!/usr/bin/env bash
# Sourced only by a hosted, disposable Supervisor rehearsal.
# No host ports, no reusable credentials, no Stack or production access.

paired_witness_prepare() {
  local work=$1 portal_stage=$2 desktop_stage=$3 profile=${4:-}
  [[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted &&
     ${GITHUB_EVENT_NAME:-} == pull_request &&
     $work == /* && -d $work && ! -L $work ]]
  local profile_args=()
  if [[ $profile == --targeted-first-card ]]; then
    [[ ${GITHUB_HEAD_REF:-} == feature/ltm2-haos-congregation-beta &&
       $(git log -1 --format=%s) == '[supervisor-ci] paired-targeted '* ]]
    profile_args+=("$profile")
  elif [[ $profile == --owned-login || $profile == --owned-cards ]]; then
    local expected=paired-owned-login
    [[ $profile == --owned-cards ]] && expected=paired-owned-cards
    [[ ${GITHUB_HEAD_REF:-} == feature/ltm2-haos-congregation-beta &&
       $(git log -1 --format=%s) == "[supervisor-ci] $expected "* ]]
  else
    [[ -z $profile && ${GITHUB_HEAD_REF:-} == feature/ltm2-g41-fictional-pair-marker ]]
  fi
  local proof="$work/paired-witness" fixture root context target
  mkdir -m 700 "$proof"
  root="$proof/inputs"
  mkdir -m 700 "$root" "$proof/secrets"
  context="$proof/image-context"
  mkdir -m 755 "$context"
  fixture="$root/ltm-haos-fictional-inputs"
  if [[ $profile == --owned-login || $profile == --owned-cards ]]; then
    # Normal pairing creates both journals. Give the fixture witness only
    # digests, and retain the three setup inputs on the runner.
    python3 - "$proof" "$profile" <<'PY'
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import sys

root = Path(sys.argv[1])
roles = ("desktop","portal","provisioner")
purposes = ("login","cards") if sys.argv[2] == "--owned-cards" else ("login",)
for purpose in purposes:
    target = root/"secrets" if purpose == "login" else root/"cards-secrets"
    if purpose == "cards":
        target.mkdir(mode=0o700)
    tokens = {role:token_urlsafe(32) for role in roles}
    operator = root/("operator-setup.json" if purpose == "login" else "operator-cards-setup.json")
    with open(operator,"x",opener=lambda file,flags:os.open(file,flags,0o600)) as stream:
        json.dump(tokens,stream)
    with (target/"marker-role-digests.json").open("x") as stream:
        json.dump({f"LTM_{key.upper()}_TOKEN_SHA256":sha256(token.encode()).hexdigest()
                   for key,token in tokens.items()},stream)
PY
  else
  # The disposable local Store gives both apps local-* DNS identities. Create
  # fixture certificates for those exact names, without altering product names.
  PYTHONPATH="$PWD:$PWD/distrikt/app${PYTHONPATH:+:$PYTHONPATH}" python3 -c '
import runpy
from scripts import ltm2_haos_peer_bridge as bridge
bridge.CHANNEL_PORTAL = "local-ltm-portal-fixture-preview"
bridge.CHANNEL_DESKTOP = "local-distrikt-beta"
runpy.run_module("scripts.prepare_haos_paired_fictional", run_name="__main__")
' --private-fictional-haos --output "$fixture" --marker-origin https://ltm-beta-version.test "${profile_args[@]}" >/dev/null
  test -f "$fixture/READY-TO-STAGE.txt"

  fi
  # These credentials never reach the product app. Only the ephemeral
  # public trust root is included in the CI-only image build contexts.
  (
    umask 077
    openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc \
      -subj '/CN=LTM isolated Supervisor witness CA' -days 1 \
      -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
      -addext 'keyUsage=critical,keyCertSign,cRLSign' \
      -keyout "$proof/ca.key" -out "$proof/ca.crt" >/dev/null 2>&1
    local host secret_dir serial
    local -a witness_hosts=(ltm-beta-version.test)
    [[ $profile != --owned-cards ]] || witness_hosts+=(ltm-beta-cards-version.test)
    for host in "${witness_hosts[@]}"; do
      secret_dir="$proof/secrets"
      serial=1
      if [[ $host == ltm-beta-cards-version.test ]]; then
        secret_dir="$proof/cards-secrets"
        serial=2
      fi
      openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc \
        -subj "/CN=$host" -keyout "$secret_dir/witness.key" -out "$proof/witness.csr" >/dev/null 2>&1
      printf '%s\n' "subjectAltName=DNS:$host" 'basicConstraints=critical,CA:FALSE' \
        'keyUsage=critical,digitalSignature' 'extendedKeyUsage=serverAuth' > "$proof/tls.ext"
      openssl x509 -req -in "$proof/witness.csr" -CA "$proof/ca.crt" -CAkey "$proof/ca.key" \
        -set_serial "$serial" -days 1 -extfile "$proof/tls.ext" -out "$secret_dir/witness.crt" >/dev/null 2>&1
    done
  )
  rm -f -- "$proof/ca.key" "$proof/witness.csr"
  for target in "$portal_stage" "$desktop_stage"; do
    [[ -d $target && ! -L $target && -f $target/Dockerfile && ! -L $target/Dockerfile &&
       ! -e $target/isolated-haos-witness.crt ]]
    install -m 644 "$proof/ca.crt" "$target/isolated-haos-witness.crt"
    if [[ $profile == --owned-login || $profile == --owned-cards ]]; then
      grep -Fxq 'isolated owned login only' "$target/ci-owned-login"
      if [[ $profile == --owned-cards ]]; then
        [[ ! -L $target/ci-owned-cards ]]
        grep -Fxq 'isolated owned cards only' "$target/ci-owned-cards"
      else
        [[ ! -e $target/ci-owned-cards && ! -L $target/ci-owned-cards ]]
      fi
    else
      printf '%s\n' 'private CI identities only' > "$target/ci-local-peer"
      chmod 644 "$target/ci-local-peer"
      printf '\nCOPY ci-local-peer ./ci-local-peer\n' >> "$target/Dockerfile"
    fi
    cat >> "$target/Dockerfile" <<'DOCKER'
# CI-only trust root for a disposable internal hostname. Never publish this build.
USER 0:0
COPY isolated-haos-witness.crt /usr/local/share/ca-certificates/isolated-haos-witness.crt
RUN update-ca-certificates
LABEL org.localterritorymanager.fixture-trust="isolated-supervisor-only"
DOCKER
    # The Desktop bootstrap intentionally starts as root and then drops.
    # Preserve the ordinary Portal package's Dockerfile final user (currently
    # the runtime launcher starts as root for the same privilege drop).
  done
  # The runner starts the real Unix TLS origin without Cloudflared. Let
  # that origin own the paired listener instead of starting it twice.
  install -m 644 tests/integration/haos_paired_marker/{Dockerfile,serve.mjs} "$context/"
  # Copy the real gateway byte for byte except its Cloudflare-only export.
  local gateway=scripts/g41-fictional-marker/beta-witness.mjs
  local adapter='export { FictionalPairMarker as BetaPairMarker } from "./worker.mjs";'
  test "$(grep -Fxc "$adapter" "$gateway")" = 1
  (umask 022; grep -Fxv "$adapter" "$gateway" > "$context/beta-witness.mjs")
  install -m 644 scripts/g41-fictional-marker/marker.mjs "$context/"
  if [[ $profile == --owned-login || $profile == --owned-cards ]]; then
    printf '%s\n' "${profile#--}" > "$proof/phase"
    printf '%s\n' "$proof/operator-setup.json"
  else
    printf '\nENV LTM_SUPERVISOR_REHEARSAL_ORIGIN=1\n' >> "$portal_stage/Dockerfile"
    for target in marker-provision.json marker-role-digests.json marker-provisioner.json; do
      install -m 600 "$fixture/operator-only/$target" "$proof/secrets/"
    done
    printf '%s\n' "$fixture"
  fi
}

paired_witness_start() {
  local outer=$1 work=$2 outer_id=$3 inner_id base mode=prepared
  [[ $outer =~ ^ltm-supervisor-[0-9]+-[0-9]+$ ]]
  inner_id="$(docker exec "$outer" docker info --format '{{.ID}}')"
  [[ -n $inner_id && $inner_id != "$outer_id" ]]
  docker exec "$outer" docker network inspect hassio >/dev/null
  base="$(docker exec "$outer" mktemp -d /mnt/supervisor/ltm-witness.XXXXXXXX)"
  [[ $base =~ ^/mnt/supervisor/ltm-witness[.][a-zA-Z0-9]{8}$ ]]
  docker cp "$work/paired-witness/image-context" "$outer:$base/context"
  docker cp "$work/paired-witness/secrets" "$outer:$base/secrets"
  docker exec "$outer" chown -R 1000:1000 "$base/secrets"
  docker exec "$outer" docker build --quiet -t ltm-paired-witness:isolated "$base/context" >/dev/null
  if [[ -f $work/paired-witness/phase ]]; then
    [[ $(cat "$work/paired-witness/phase") == owned-login ||
       $(cat "$work/paired-witness/phase") == owned-cards ]]
    mode=operator
  fi
  docker exec "$outer" docker run -d --name ltm-paired-witness --network hassio \
    --network-alias ltm-beta-version.test --cap-drop ALL --security-opt no-new-privileges \
    --sysctl net.ipv4.ip_unprivileged_port_start=0 \
    --mount "type=bind,src=$base/secrets,dst=/run/fixture,readonly" \
    --env LTM_ISOLATED_HAOS_WITNESS=1 --env "LTM_ISOLATED_HAOS_WITNESS_MODE=$mode" ltm-paired-witness:isolated >/dev/null
  local attempt
  for ((attempt=0; attempt<40; attempt++)); do
    if docker exec "$outer" docker logs ltm-paired-witness 2>&1 |
      grep -Fxq 'Isolated HAOS HTTPS version witness ready.'; then break; fi
    if [[ $(docker exec "$outer" docker inspect --format '{{.State.Running}}' ltm-paired-witness) != true ]]; then
      attempt=40
      break
    fi
    sleep 1
  done
  if (( attempt == 40 )); then
    echo 'The isolated HTTPS version witness did not start.' >&2
    docker exec "$outer" docker logs --tail 12 ltm-paired-witness 2>&1 |
      grep -Ei '^[a-zA-Z]*Error[: \[]|^Node.js v|workerd|GLIBC|permission denied|not found|module' |
      grep -Eiv 'authorization|bearer|cookie|secret|password|token' | cut -c1-260 >&2 || true
    return 1
  fi
  if [[ $mode == operator ]]; then
    if [[ $(cat "$work/paired-witness/phase") == owned-cards ]]; then
      docker cp "$work/paired-witness/cards-secrets" "$outer:$base/cards-secrets"
      docker exec "$outer" chown -R 1000:1000 "$base/cards-secrets"
      docker exec "$outer" docker run -d --name ltm-paired-cards-witness --network hassio \
        --network-alias ltm-beta-cards-version.test --cap-drop ALL --security-opt no-new-privileges \
        --sysctl net.ipv4.ip_unprivileged_port_start=0 \
        --mount "type=bind,src=$base/cards-secrets,dst=/run/fixture,readonly" \
        --env LTM_ISOLATED_HAOS_WITNESS=1 --env LTM_ISOLATED_HAOS_WITNESS_MODE=operator \
        --env LTM_ISOLATED_HAOS_WITNESS_HOST=ltm-beta-cards-version.test ltm-paired-witness:isolated >/dev/null
      for ((attempt=0; attempt<40; attempt++)); do
        if docker exec "$outer" docker logs ltm-paired-cards-witness 2>&1 |
          grep -Fxq 'Isolated HAOS HTTPS version witness ready.'; then return 0; fi
        if [[ $(docker exec "$outer" docker inspect --format '{{.State.Running}}' ltm-paired-cards-witness) != true ]]; then
          break
        fi
        sleep 1
      done
      echo 'The isolated card HTTPS witness did not start.' >&2
      return 1
    fi
    return 0
  fi
  local inputs="$work/paired-witness/inputs/ltm-haos-fictional-inputs"
  # Establish the committed Desk revision by one authenticated transition.
  # The writer token is streamed over stdin, never mounted or logged.
  jq -cn --slurpfile cfg "$inputs/desktop-data/ltm2-data-version-desktop/beta-data-version.json" \
    --slurpfile chain "$inputs/operator-only/marker-desktop-bootstrap.json" \
    --rawfile ca "$work/paired-witness/ca.crt" '{configuration:$cfg[0],actions:$chain[0],ca:$ca}' |
  docker exec -i "$outer" docker exec -i --user 1000:1000 ltm-paired-witness node -e '
    const https = require("node:https"), fs = require("node:fs");
    (async () => {
      const { configuration, actions, ca } = JSON.parse(fs.readFileSync(0, "utf8"));
      const host = "ltm-beta-version.test";
      if (configuration.origin !== "https://" + host || configuration.role !== "desktop" ||
          !/^[A-Za-z0-9_-]{43}$/.test(configuration.token) || actions.length !== 3 ||
          actions.map(item => item.op).join(",") !== "prepare,finish,verify") throw Error();
      const states = ["held","committed","verified"];
      for (const [i, action] of actions.entries()) {
        const body = JSON.stringify(action);
        await new Promise((resolve, reject) => {
          const req = https.request({host:"127.0.0.1", port:443, servername:host, ca,
            path:"/v1/marker", method:"POST", headers:{host,"content-type":"application/json",
            "content-length":Buffer.byteLength(body), authorization:"Bearer "+configuration.token}},
            res => {
              let reply = "";
              res.on("data", chunk => { reply += chunk; if (reply.length > 128) req.destroy(Error()); });
              res.on("end", () => {
                if (res.statusCode === 200 && reply === JSON.stringify({state:states[i]})) resolve();
                else reject(Error());
              });
            });
          req.setTimeout(3000, () => req.destroy(Error()));
          req.on("error", reject);
          req.end(body);
        });
      }
      console.log("Isolated marker accepted the fictional Desktop first reservation revision.");
    })().catch(() => { console.error("Fictional marker bootstrap failed."); process.exitCode = 1; });
  '
}

paired_witness_install_inputs() {
  local outer=$1 fixture=$2 desktop=$3 portal_data=$4 portal_config=$5
  [[ $outer =~ ^ltm-supervisor-[0-9]+-[0-9]+$ && -f $fixture/READY-TO-STAGE.txt && ! -L $fixture ]]
  case "$desktop" in
    /mnt/supervisor/apps/data/local_distrikt_beta|/mnt/supervisor/addons/data/local_distrikt_beta) ;;
    *) return 64 ;;
  esac
  case "$portal_data" in
    /mnt/supervisor/apps/data/local_ltm_portal_fixture_preview|/mnt/supervisor/addons/data/local_ltm_portal_fixture_preview) ;;
    *) return 64 ;;
  esac
  case "$portal_config" in
    /mnt/supervisor/app_configs/local_ltm_portal_fixture_preview|/mnt/supervisor/addon_configs/local_ltm_portal_fixture_preview) ;;
    *) return 64 ;;
  esac
  local stage nested
  for nested in app_local_distrikt_beta addon_local_distrikt_beta \
      app_local_ltm_portal_fixture_preview addon_local_ltm_portal_fixture_preview; do
    if [[ $(docker exec "$outer" docker inspect --format '{{.State.Running}}' "$nested" 2>/dev/null || true) == true ]]; then
      echo 'Stop both isolated apps before staging the paired fictional inputs.' >&2
      return 1
    fi
  done
  stage="$(docker exec "$outer" mktemp -d /mnt/supervisor/ltm-inputs.XXXXXXXX)"
  [[ $stage =~ ^/mnt/supervisor/ltm-inputs[.][a-zA-Z0-9]{8}$ ]]
  docker cp "$fixture/desktop-data" "$outer:$stage/desktop"
  docker cp "$fixture/portal-data" "$outer:$stage/portal"
  docker cp "$fixture/portal-config" "$outer:$stage/config"
  docker exec "$outer" bash -euo pipefail -c '
    desktop=$1 portal=$2 config=$3 source=$4
    for parent in "$desktop" "$portal" "$portal/ltm2-private-home" "$config"; do
      test -d "$parent" && test ! -L "$parent"
      test "$(realpath "$parent")" = "$parent"
    done
    # A previous update may already have created a fresh local workspace;
    # reject it rather than replacing even fictional previously owned data.
    targets=(
      "$desktop/ltm-2.0-beta-fictional"
      "$desktop/ltm-desktop-peer-fictional-beta1"
      "$desktop/ltm2-data-version-desktop"
      "$portal/ltm2-private-home/paired-fictional-beta"
      "$config/fictional-peer"
      "$config/ltm2-data-version-portal"
    )
    for dest in "${targets[@]}"; do test ! -e "$dest" && test ! -L "$dest"; done
    test -z "$(find "$source" ! -type d ! -type f -print -quit)"
    install_new() {
      local src=$1 dest=$2 uid=$3
      test -d "$src" && test ! -L "$src"
      mkdir -m 700 -- "$dest"  # No overwrite, including concurrent creation.
      cp -a -- "$src/." "$dest/"
      chown -R "$uid:$uid" "$dest"
    }
    install_new "$source/desktop/ltm-2.0-beta-fictional"       "${targets[0]}" 10002
    install_new "$source/desktop/ltm-desktop-peer-fictional-beta1" "${targets[1]}" 10002
    install_new "$source/desktop/ltm2-data-version-desktop"    "${targets[2]}" 10002
    install_new "$source/portal/ltm2-private-home/paired-fictional-beta" "${targets[3]}" 10001
    install_new "$source/config/fictional-peer"             "${targets[4]}" 10001
    install_new "$source/config/ltm2-data-version-portal"    "${targets[5]}" 10001
  ' bash "$desktop" "$portal_data" "$portal_config" "$stage"
  docker exec "$outer" rm -r -- "$stage"
}
