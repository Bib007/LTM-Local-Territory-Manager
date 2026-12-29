#!/usr/bin/env bash
# Intentional hosted-only restriction: no user's Home Assistant is accessed.
set -euo pipefail
umask 077
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted &&
   ${GITHUB_REF:-} == refs/heads/test/beta13-supervisor-upgrade ]] || exit 64
d=37fd4e06676931ab8356ae17b51e62a0a13f959b
p=5d3038f7ce70c6a16a7f89afbee9c48a1ec16d98
old=2.0.0-beta.12
new=2.0.0-beta.13
temp=$(mktemp -d "$RUNNER_TEMP/ltm-upgrade.XXXXXX")
name="ltm13-${GITHUB_RUN_ID}"
store=/mnt/supervisor/apps/local/ltm-test
image=ghcr.io/home-assistant/devcontainer@sha256:5f035ed098b61fc4ea2a9f8da476b09f701c4a12aec3b99cc93d37d80398ed04
cleanup() { docker rm -fv "$name" >/dev/null 2>&1 || true; }
phase=preparation
finish() {
  local rc=$?
  if ((rc!=0)); then
    echo "::error::Upgrade test stopped at ${phase} (exit ${rc})"
    if docker inspect "$name" >/dev/null 2>&1; then
      docker exec "$name" docker ps -a --format '{{.Names}} {{.Status}}' || true
      docker exec "$name" bash -c 'tail -100 /tmp/ltm-supervisor-bootstrap.log' || true
      for id in local_distrikt_beta local_ltm_portal_fixture_preview; do
        timeout 10 docker exec "$name" ha apps logs "$id" 2>&1 | tail -70 || true
      done
    fi
  fi
  cleanup
}
trap finish EXIT
git fetch --no-tags --depth=1 origin "$d" "$p"
git worktree add --detach "$temp/source" "$d"
test "$(sha256sum scripts/beta13-qa-candidate.patch | cut -d' ' -f1)" = 4e096b1cf4c428f8e646ed3500493eb1e43f0342448ca682c883478cd4f7f0cb
git -C "$temp/source" -c user.name='LTM QA' -c user.email='qa@example.invalid' am "$PWD/scripts/beta13-qa-candidate.patch"
qa=6f588e4d84ffd9ca07e957c9bab72ae09ae13e66
git fetch --no-tags --depth=1 origin "$qa"
for path in beta13-acknowledged-account beta13-existing-loan-append beta13-active-addressed-claim beta13-ack-active-loan beta13-normal-issue-route; do
  git show "$qa:scripts/$path.patch" > "$temp/$path.patch"
  git -C "$temp/source" apply "$temp/$path.patch"
done
test "$(sha256sum scripts/beta13-protected-profile.patch | cut -d' ' -f1)" = d16e4ffcf6c1bb2b24b8f2611d426ed14d4bd6aab128d1fd97e1e077ee6606d6
git -C "$temp/source" apply "$PWD/scripts/beta13-protected-profile.patch"
(
  cd "$temp/source"
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:distrikt:distrikt/app:tests python3 -m unittest test_beta13_protected_profile
)
git -C "$temp/source" add distrikt
git -C "$temp/source" -c user.name='LTM QA' -c user.email='qa@example.invalid' commit -m 'Stage exact paired candidate already tested on GitHub'

for stage in old new; do mkdir "$temp/$stage"; done
git archive "$d" distrikt | tar -xf - -C "$temp/old"
git archive "$p" ltm_portal_fixture_preview | tar -xf - -C "$temp/old"
cp -a "$temp/old/." "$temp/new/"
python3 - "$temp" <<'PY'
from pathlib import Path
import subprocess,sys
temp=Path(sys.argv[1])
src=temp/'source'
old,new=temp/'old',temp/'new'
changes=subprocess.check_output(['git','-C',str(src),'diff','--name-only',
    '37fd4e06676931ab8356ae17b51e62a0a13f959b']).decode().splitlines()
for filename in changes:
    if not filename.startswith('distrikt/'):
        continue
    (new/filename).write_bytes((src/filename).read_bytes())
    if not filename.startswith(('distrikt/portal/','distrikt/app/')) or filename=='distrikt/app/server.py':
        continue
    portal_rel=filename if filename.startswith('distrikt/app/') else filename[9:]
    before=old/'ltm_portal_fixture_preview'/portal_rel
    after=new/'ltm_portal_fixture_preview'/portal_rel
    if before.exists():
        assert before.read_bytes()==(old/filename).read_bytes(), filename
    after.parent.mkdir(exist_ok=True,parents=True)
    after.write_bytes((src/filename).read_bytes())
for name in ('distrikt/Dockerfile','distrikt/config.yaml','distrikt/app/server.py',
             'distrikt/normal_private_beta.py','ltm_portal_fixture_preview/Dockerfile',
             'ltm_portal_fixture_preview/config.json'):
    p=new/name
    s=p.read_text()
    assert '2.0.0-beta.12' in s
    p.write_text(s.replace('2.0.0-beta.12','2.0.0-beta.13'))
for name in ('distrikt/Dockerfile','ltm_portal_fixture_preview/Dockerfile'):
    p=new/name
    p.write_text(p.read_text()+'\nENV LTM_CONGREGATION_CARD_REHEARSAL=1\n')
candidate='cca068092e423dfb159569427cb2dff742f860e1'
(new/'distrikt/source-commit.txt').write_text(candidate+'\n')
for name in ('distrikt/Dockerfile','ltm_portal_fixture_preview/Dockerfile'):
    import re
    p=new/name
    p.write_text(re.sub(r'org.opencontainers.image.revision="[a-f0-9]{40}"',
                        'org.opencontainers.image.revision="'+candidate+'"',p.read_text()))
PY
# The job umask protects its runtime state. Normalize only the Git-tracked
# package source trees before Docker COPY, so the existing non-root app
# users can read migrations and traverse source directories.
for stage in old new; do
  for slug in distrikt ltm_portal_fixture_preview; do
    find "$temp/$stage/$slug" -type d -exec chmod a+rx {} +
    find "$temp/$stage/$slug" -type f -exec chmod a+r {} +
  done
done
# Scope guard: only the official nested daemon on this disposable hosted runner.
phase=supervisor-bootstrap
echo "== $phase =="
outer=$(docker info --format '{{.ID}}')
docker run -d --name "$name" --privileged --env SUPERVISOR_CHANNEL=stable \
  --env WORKSPACE_DIRECTORY="$store" --volume /var/lib/docker \
  --volume /var/lib/containerd --volume /mnt/supervisor --tmpfs /tmp "$image" >/dev/null
ha(){ timeout 300 docker exec "$name" ha "$@"; }
wait_for(){
  local end=$((SECONDS+$1)); shift
  until "$@"; do
    if ((SECONDS >= end)); then echo "Timed out: $*" >&2; return 1; fi
    sleep 5
  done
}
inner(){
  local other
  other=$(timeout 8 docker exec "$name" docker info --format '{{.ID}}' 2>/dev/null) || return
  [[ -n "$other" && "$other" != "$outer" ]]
}
ready(){ timeout 12 docker exec "$name" ha supervisor info --raw-json 2>/dev/null | jq -e '.result=="ok"' >/dev/null; }
offers(){
  timeout 12 docker exec "$name" ha store apps --raw-json 2>/dev/null |
    jq -e --arg id "$1" --arg v "$2" 'any((.data.addons // .data.apps // .data // [])[]; .slug==$id and ((.version_latest // .version)==$v))' >/dev/null
}
started(){
  timeout 12 docker exec "$name" ha apps info "$1" --raw-json 2>/dev/null |
    jq -e --arg v "$2" '.result=="ok" and .data.version==$v and .data.state=="started"' >/dev/null
}
reload(){
  local output
  if ! output=$(ha store reload 2>&1); then
    [[ "$output" == *'context deadline exceeded (Client.Timeout exceeded while awaiting headers)'* ]] || { echo "$output" >&2; return 1; }
    sleep 10
    ha store reload
  fi
}
inside_app(){
  local id=$1; shift
  local c
  for c in "app_$id" "addon_$id" $(docker exec "$name" docker ps --format '{{.Names}}' | grep -E "(^|_)${id}$" || true); do
    if docker exec "$name" docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null | grep -Fxq true; then
      docker exec "$name" docker exec "$c" "$@"; return
    fi
  done
  return 1
}
wait_for 120 inner
docker exec "$name" mkdir -p "$store"
docker exec "$name" bash devcontainer_bootstrap
docker exec -d "$name" bash -c 'supervisor_run >/tmp/ltm-supervisor-bootstrap.log 2>&1'
wait_for 120 inner
wait_for 360 ready
docker exec "$name" mkdir -p "$store"

d_id=local_distrikt_beta
p_id=local_ltm_portal_fixture_preview
phase=baseline-store
for slug in distrikt ltm_portal_fixture_preview; do docker cp "$temp/old/$slug" "$name:$store/"; done
reload
docker exec "$name" ha store apps --raw-json | jq -c '{result,data_keys:(.data|keys),apps:[(.data.apps // .data.addons // [])[]|select(.slug|startswith("local_"))|{slug,version,version_latest}]}'
for id in "$d_id" "$p_id"; do
  phase="install-beta12-$id"; echo "== $phase =="
  wait_for 75 offers "$id" "$old"
  ha apps install "$id"
done
phase=baseline-options; echo "== $phase =="
# This is a throwaway password in the nested test app only.
docker exec "$name" docker exec hassio_cli sh -ec '
    test -n "$SUPERVISOR_TOKEN"
    wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" --header "Content-Type: application/json" \
      --post-data "{\"options\":{\"password\":\"Fictional-CI-only-2456\",\"congregation_peer_transport\":false,\"private_pc_browser\":false,\"access_host\":\"homeassistant.local\",\"drift_status\":false}}" \
      http://supervisor/addons/local_distrikt_beta/options
' | jq -e '.result=="ok"' >/dev/null
for id in "$d_id" "$p_id"; do
  phase="start-beta12-$id"; echo "== $phase =="
  ha apps start "$id"
  wait_for 90 started "$id" "$old"
done
phase=baseline-health; echo "== $phase =="
health(){ inside_app "$1" python -c 'import urllib.request,sys; assert urllib.request.urlopen(sys.argv[1],timeout=5).status==200' "$2"; }
wait_for 45 health "$d_id" http://127.0.0.1:8788/api/ping
wait_for 45 health "$p_id" http://127.0.0.1:8099/health
phase=seed-protected-beta12; echo "== $phase =="
inside_app "$d_id" python -c '
from datetime import date
from hashlib import sha256
from pathlib import Path
from contextlib import closing
from zipfile import ZipFile
import os,json
from paired_runtime import TRACK,BETA10,RECEIPT,inventory,paired_existing_profile
from access import Access
from store import Store
owned=Path("/data")
volume=owned/".beta12-admission-fixture"
volume.mkdir(mode=0o700)
root,deploy=volume/TRACK,volume/"ltm-deployment"
root.mkdir(mode=0o700)
deploy.mkdir(mode=0o700,exist_ok=True)
os.umask(0o077)
with closing(Store(root)) as source:
  card=source.mutate("card.save",{"number":"700","name":"Earlier fictional card"})["id"]
  actor=source.mutate("publisher.save",{"name":"Fictional publisher","group":"Example"})["id"]
  source.mutate("loan.issue",{"card_id":card,"publisher_id":actor,
                              "from_box":True,"date":date.today().isoformat()})
Access(root,"Fictional-CI-only-2456")
backup=volume/"fictional-beta10-backup.zip"
with ZipFile(backup,"x") as archive:
  for f in root.iterdir():
    archive.write(f,arcname=f.name)
receipt=volume/RECEIPT
receipt.write_text(json.dumps({"private_fictional":True,"source":BETA10,"candidate":"8fe2157002799452d608603c3bc0ea5ce72d30cb",
  "profile":inventory(root),"backup_sha256":sha256(backup.read_bytes()).hexdigest(),
  "rollback":"beta10-identical-record-digest"}))
for f in [volume,root,deploy,backup,receipt,*root.iterdir()]:
  os.chown(f,10002,10002)

# Let the original Beta 12 code complete the original admission inside an
# app-owned test directory. Then move the already-admitted fixture into the
# disposable add-on volume; do not make /data writable by the runtime user.
pid=os.fork()
if pid==0:
  os.setgroups([])
  os.setgid(10002)
  os.setuid(10002)
  assert paired_existing_profile(volume,"8fe2157002799452d608603c3bc0ea5ce72d30cb")==root
  os._exit(0)
assert os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])==0
assert not receipt.exists()
dest=owned/"ltm-deployment"
dest.mkdir(mode=0o700,exist_ok=True)
os.chown(dest,10002,10002)
proof=deploy/"paired-existing-profile.json"
for old,new in ((root,owned/TRACK),(backup,owned/backup.name),(proof,dest/proof.name)):
  assert not os.path.lexists(new)
  old.rename(new)
deploy.rmdir()
volume.rmdir()

'
ha apps stop "$d_id"
opts=$(jq -cn '{options:{password:"Fictional-CI-only-2456", congregation_peer_transport:true,
   private_pc_browser:false, access_host:"homeassistant.local", drift_status:false}}')
docker exec "$name" docker exec hassio_cli sh -ec '
    test -n "$SUPERVISOR_TOKEN"
    wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" --header "Content-Type: application/json" \
      --post-data "$1" http://supervisor/addons/local_distrikt_beta/options
' sh "$opts" | jq -e '.result=="ok"' >/dev/null
phase=verify-protected-beta12; echo "== $phase =="
ha apps start "$d_id"
wait_for 90 started "$d_id" "$old"
wait_for 45 health "$d_id" http://127.0.0.1:8788/api/ping
protected_fingerprint(){
  inside_app "$d_id" python -c '
from hashlib import sha256
from pathlib import Path
import json
from urllib.request import urlopen
from access import Access
from store import Store
from contextlib import closing
from paired_runtime import TRACK,RECEIPT
import sys
volume=Path("/data")
root=volume/TRACK
proof=volume/"ltm-deployment/paired-existing-profile.json"
assert not (volume/RECEIPT).exists()
assert json.loads(proof.read_bytes())["candidate"]=="8fe2157002799452d608603c3bc0ea5ce72d30cb"
assert Access(root).verify("Fictional-CI-only-2456")
with closing(Store(root)) as opened:
  cards=[card for card in opened.state()["cards"] if card["number"]=="700"]
  assert len(cards)==1 and opened.active_loan(cards[0]["id"]) is not None
with urlopen("http://127.0.0.1:8788/api/ping",timeout=5) as reply:
  payload=json.load(reply)
  assert payload["version"]==sys.argv[1]
print(sha256(b"".join(f.read_bytes() for f in (proof,root/".ltm-beta1-fictional-profile",
      root/"access.json",volume/"fictional-beta10-backup.zip"))).hexdigest())
' "$1"
}
original_profile=$(protected_fingerprint "$old")
[[ "$original_profile" =~ ^[0-9a-f]{64}$ ]]
inside_app "$p_id" python -c 'from pathlib import Path; Path("/data/ltm2-private-home/.beta13-upgrade-ci").write_text("fictional-beta12-persistence")'
for id in "$d_id" "$p_id"; do ha apps stop "$id"; done
phase=stage-beta13-source; echo "== $phase =="
# docker cp does not reliably stage files into a running container's tmpfs.
# Use the disposable Supervisor volume, outside the local Store scan roots.
incoming="/mnt/supervisor/ltm13-staging-$GITHUB_RUN_ID"
docker exec "$name" mkdir "$incoming"
for slug in distrikt ltm_portal_fixture_preview; do
  docker cp "$temp/new/$slug" "$name:$incoming/"
  docker exec "$name" sh -ec '
    test -d "$1/$3" && test -f "$2/$3/Dockerfile"
    mv "$1/$3" "$2/$3-before"
    if ! mv "$2/$3" "$1/$3"; then
      mv "$2/$3-before" "$1/$3"
      exit 1
    fi
  ' sh "$store" "$incoming" "$slug"
done
phase=upgrade-store; echo "== $phase =="
reload
for id in "$d_id" "$p_id"; do
  phase="upgrade-beta13-$id"; echo "== $phase =="
  wait_for 75 offers "$id" "$new"
  ha apps update "$id"
  ha apps start "$id"
  wait_for 90 started "$id" "$new"
done
phase=candidate-health; echo "== $phase =="
wait_for 45 health "$d_id" http://127.0.0.1:8788/api/ping
wait_for 45 health "$p_id" http://127.0.0.1:8099/health
phase=verify-persistence; echo "== $phase =="
[[ $(protected_fingerprint "$new") == "$original_profile" ]]
inside_app "$p_id" python -c 'from pathlib import Path; assert Path("/data/ltm2-private-home/.beta13-upgrade-ci").read_text()=="fictional-beta12-persistence"'
ha apps restart "$d_id"
wait_for 90 started "$d_id" "$new"
wait_for 45 health "$d_id" http://127.0.0.1:8788/api/ping
[[ $(protected_fingerprint "$new") == "$original_profile" ]]
echo "Both apps upgraded in place. Beta 13 Desktop reopened the exact protected Beta 12 approval, old login and active loan after restart."
