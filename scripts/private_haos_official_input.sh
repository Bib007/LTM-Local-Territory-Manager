#!/usr/bin/env bash
# Explicit stock input acquisition only. No HA guest, private access, or OCI pulls.
set -euo pipefail
umask 077
if [[ $# != 2 || $1 != --private-fictional || -z $2 ]]; then
  echo 'Usage: private_haos_official_input.sh --private-fictional NEW_OUTPUT_DIRECTORY' >&2
  exit 64
fi
parent=$(dirname -- "$2")
name=$(basename -- "$2")
[[ "$name" != . && "$name" != .. ]] || exit 64
mkdir -- "$2"
stage=$(mktemp -d -- "$parent/$name/.extract.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
asset=haos_ova-18.3.qcow2.xz
url=https://github.com/home-assistant/operating-system/releases/download/18.3/$asset
expected=fae6a728768cc10aff60d4820bfcd40d64cd77fab82c8bd92af13b3d9d414090
# -q disables caller-specific curlrc. No cookies, credentials, or asset override.
curl -q --fail --location --max-redirs 3 --proto '=https' --proto-redir '=https' \
  --silent --show-error --connect-timeout 10 --max-time 120 --max-filesize 536870912 \
  --output "$stage/$asset" "$url"
printf '%s  %s\n' "$expected" "$asset" > "$stage/official-sha256.txt"
(cd "$stage"; sha256sum --strict -c official-sha256.txt)
# Keep the stock stage separate from the prewarmed rehearsal disk. Limit expansion.
(
  ulimit -f 4194304
  timeout 60 xz --memlimit-decompress=256MiB -dc -- "$stage/$asset" > "$stage/stock-haos-18.3.qcow2"
)
(cd "$stage"; sha256sum stock-haos-18.3.qcow2 > stock-sha256.txt)
mv -- "$stage/official-sha256.txt" "$stage/stock-sha256.txt" "$stage/stock-haos-18.3.qcow2" "$2/"
printf '%s\n' 'Official stock HAOS disk verified; NOT prewarmed and no Supervisor readiness claimed.'
