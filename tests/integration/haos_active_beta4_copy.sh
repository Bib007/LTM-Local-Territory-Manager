#!/usr/bin/env bash
# Runs inside the disposable nested Supervisor after both apps are confirmed
# stopped. Copies both bound app volumes; never restores or edits the originals.
set -euo pipefail
umask 077
[[ $# == 3 ]] || exit 64
desktop=$1
portal=$2
archive=$3
[[ $desktop == /* && $portal == /* && $archive == /* &&
   $desktop != "$portal" && $archive != "$desktop"* && $archive != "$portal"* &&
   $desktop != "$archive"* && $portal != "$archive"* &&
   ! -e $archive && ! -L $archive ]] || exit 64
# Require canonical directories, not alternate mounts or symlinked ancestors.
[[ $(realpath -e -- "$desktop") == "$desktop" &&
   $(realpath -e -- "$portal") == "$portal" &&
   $(realpath -e -- "$(dirname -- "$archive")") == "$(dirname -- "$archive")" ]]
[[ -d $desktop/ltm-deployment && -d $portal/ltm-deployment ]]
digest() (
    cd -- "$1" || exit 1
    [[ -z $(find . ! -type d ! -type f -print -quit) ]] || exit 1
    [[ -n $(find ./ltm-deployment -type f -name '*.sqlite3' -print -quit) ]] || exit 1
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum | sha256sum | cut -d ' ' -f1
)
desk_before=$(digest "$desktop")
port_before=$(digest "$portal")
mkdir -m 700 -- "$archive"
cp -a -- "$desktop" "$archive/desktop"
cp -a -- "$portal" "$archive/portal"
[[ $(digest "$archive/desktop") == "$desk_before" && $(digest "$desktop") == "$desk_before" &&
   $(digest "$archive/portal") == "$port_before" && $(digest "$portal") == "$port_before" ]]
printf '%s\n' 'Both stopped fictional app volumes copied and verified byte for byte.'
