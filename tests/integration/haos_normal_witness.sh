#!/usr/bin/env bash
# Called only by the normal fictional Supervisor rehearsal. Does not expose a host port.
normal_witness_start() {
  local outer=$1 work=$2 outer_id=$3 inner_id base proof="$2/normal-witness"
  local mode=${4:-}
  if ! [[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted &&
          $outer =~ ^ltm-supervisor-[0-9]+-[0-9]+$ ]]; then
    echo 'LTM-SYNTHETIC-UPGRADE witness-runner-denied' >&2
    return 1
  fi
  if ! [[ ${GITHUB_EVENT_NAME:-} == pull_request &&
          ${GITHUB_HEAD_REF:-} == feature/ltm2-haos-congregation-beta ]]; then
    if ! { [[ $mode == --active-beta4-upgrade ]] && beta7_synthetic_upgrade_context; } &&
       ! { [[ $mode == --normal-journey ]] && beta7_synthetic_first_pair_context; }; then
      echo 'LTM-SYNTHETIC-UPGRADE witness-context-denied' >&2
      return 1
    fi
  fi
  inner_id="$(docker exec "$outer" docker info --format '{{.ID}}')"
  [[ -n $inner_id && $inner_id != "$outer_id" ]]
  docker exec "$outer" docker network inspect hassio >/dev/null
  mkdir -m 700 "$proof" "$proof/secrets"
  mkdir -m 755 "$proof/image"
  python3 - "$proof" <<'PY'
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import sys
root=Path(sys.argv[1])
tokens={kind:{role:token_urlsafe(32) for role in ("desktop","portal","provisioner")}
        for kind in ("account","cards","directory")}
for kind, filename, prefix in (("account","marker-role-digests.json","LTM_"),
                                ("cards","card-role-digests.json","LTM_CARD_"),
                                ("directory","directory-role-digests.json","LTM_DIRECTORY_")):
    with (root/"secrets"/filename).open("x") as target:
        json.dump({prefix+role.upper()+"_TOKEN_SHA256":sha256(token.encode()).hexdigest()
                   for role,token in tokens[kind].items()},target)
with (root/"operator.json").open("x") as target:
    json.dump(tokens,target)
PY
  (
    umask 077
    openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc       -subj '/CN=LTM normal isolated witness CA' -days 1       -addext 'basicConstraints=critical,CA:TRUE,pathlen:0'       -addext 'keyUsage=critical,keyCertSign,cRLSign'       -keyout "$proof/ca.key" -out "$proof/ca.crt" >/dev/null 2>&1
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc       -subj '/CN=ltm-beta-version.test' -keyout "$proof/secrets/witness.key"       -out "$proof/witness.csr" >/dev/null 2>&1
    printf '%s\n' 'subjectAltName=DNS:ltm-beta-version.test' 'basicConstraints=critical,CA:FALSE'       'keyUsage=critical,digitalSignature' 'extendedKeyUsage=serverAuth' > "$proof/tls.ext"
    openssl x509 -req -in "$proof/witness.csr" -CA "$proof/ca.crt" -CAkey "$proof/ca.key"       -set_serial 1 -days 1 -extfile "$proof/tls.ext" -out "$proof/secrets/witness.crt" >/dev/null 2>&1
    rm -f -- "$proof/ca.key" "$proof/witness.csr"
  )
  install -m 644 tests/integration/haos_paired_marker/{Dockerfile,serve.mjs} "$proof/image/"
  local adapter='export { FictionalPairMarker as BetaPairMarker } from "./worker.mjs";'
  [[ $(grep -Fxc "$adapter" scripts/g41-fictional-marker/beta-witness.mjs) == 1 ]]
  (umask 022; grep -Fxv "$adapter" scripts/g41-fictional-marker/beta-witness.mjs > "$proof/image/beta-witness.mjs")
  install -m 644 scripts/g41-fictional-marker/marker.mjs "$proof/image/"
  base="$(docker exec "$outer" mktemp -d /mnt/supervisor/ltm-normal-witness.XXXXXXXX)"
  [[ $base =~ ^/mnt/supervisor/ltm-normal-witness[.][a-zA-Z0-9]{8}$ ]]
  docker cp "$proof/image" "$outer:$base/image"
  docker cp "$proof/secrets" "$outer:$base/secrets"
  docker exec "$outer" chown -R 1000:1000 "$base/secrets"
  docker exec "$outer" docker build --quiet -t ltm-normal-witness:isolated "$base/image" >/dev/null
  docker exec "$outer" docker run -d --name ltm-normal-witness --network hassio     --network-alias ltm-beta-version.test --cap-drop ALL --security-opt no-new-privileges     --sysctl net.ipv4.ip_unprivileged_port_start=0     --mount "type=bind,src=$base/secrets,dst=/run/fixture,readonly"     --env LTM_ISOLATED_HAOS_WITNESS=1 --env LTM_ISOLATED_HAOS_WITNESS_MODE=normal     ltm-normal-witness:isolated >/dev/null
  for ((attempt=0; attempt<30; attempt++)); do
    if docker exec "$outer" docker logs ltm-normal-witness 2>&1 |
      grep -Fxq 'Isolated HAOS HTTPS version witness ready.'; then return 0; fi
    sleep 1
  done
  echo 'The isolated normal witness did not start.' >&2
  return 1
}
