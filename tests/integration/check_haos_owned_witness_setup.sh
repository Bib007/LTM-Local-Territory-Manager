#!/usr/bin/env bash
# Readiness check for the private dual-witness bundle. No Docker or deployment.
set -euo pipefail
umask 077
root="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
cd "$temp"
ln -s "$root/tests" tests
ln -s "$root/scripts" scripts
git init -q
git -c user.email=fixture@example.test -c user.name=Fixture commit -q --allow-empty \
  -m '[supervisor-ci] paired-owned-cards smoke'
mkdir -m 700 work portal desktop
for app in portal desktop; do
  printf '%s\n' 'isolated owned login only' > "$app/ci-owned-login"
  printf '%s\n' 'isolated owned cards only' > "$app/ci-owned-cards"
  printf '%s\n' 'FROM scratch' > "$app/Dockerfile"
done
source tests/integration/haos_paired_witness_setup.sh
export GITHUB_ACTIONS=true RUNNER_ENVIRONMENT=github-hosted GITHUB_EVENT_NAME=pull_request
export GITHUB_HEAD_REF=feature/ltm2-haos-congregation-beta
login="$(set -e; paired_witness_prepare "$temp/work" "$temp/portal" "$temp/desktop" --owned-cards)"
proof="$temp/work/paired-witness"
[[ $login == "$proof/operator-setup.json" && $(cat "$proof/phase") == owned-cards ]]
openssl verify -CAfile "$proof/ca.crt" -verify_hostname ltm-beta-version.test \
  "$proof/secrets/witness.crt" >/dev/null
openssl verify -CAfile "$proof/ca.crt" -verify_hostname ltm-beta-cards-version.test \
  "$proof/cards-secrets/witness.crt" >/dev/null
if openssl verify -CAfile "$proof/ca.crt" -verify_hostname ltm-beta-cards-version.test \
  "$proof/secrets/witness.crt" >/dev/null 2>&1; then
  exit 1
fi
python3 - "$proof" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys
root = Path(sys.argv[1])
seen = set()
for file,dir_ in (("operator-setup.json","secrets"),("operator-cards-setup.json","cards-secrets")):
    p = root/file
    assert p.stat().st_mode & 0o077 == 0
    tokens = json.loads(p.read_bytes())
    marker = json.loads((root/dir_/"marker-role-digests.json").read_bytes())
    assert marker == {f"LTM_{role.upper()}_TOKEN_SHA256":sha256(token.encode()).hexdigest()
                      for role,token in tokens.items()}
    for value in tokens.values():
        assert value not in seen
        seen.add(value)
assert len(seen) == 6 and not (root/"ca.key").exists()
PY
echo 'The two isolated witness inputs have distinct TLS names and role credentials.'
