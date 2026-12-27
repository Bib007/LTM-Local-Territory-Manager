"""Normal empty Desktop install/start/restart, with no Portal installed."""
import json
import re
import sys
from secrets import token_urlsafe

from haos_supervisor_normal_transport import _DESKTOP_HTTP_READY, _VERSIONS
from haos_supervisor_owned_startup import DESK, PORT, SLUGS, DESKTOP_LOOPBACK, InstalledOwnedPair

_LOCAL_PAPER = DESKTOP_LOOPBACK + r"""
config=json.load(sys.stdin)
before=config["phase"]=="fresh"
if before:
    expect(call("/api/login",{"password":config["bootstrap"]}).get("ok") is True,"f31-empty-login")
    csrf=csrf_token()
    expect(call("/api/profiles/activate",{"confirmation":"AKTIVÉR PROFILER","name":"TEST HAOS Admin",
           "password":config["administrator"]}).get("ok") is True,"f31-empty-profile-activate")
expect(call("/api/login",{"name":"TEST HAOS Admin","password":config["administrator"]})
       .get("ok") is True,"f31-empty-profile-login")
csrf=csrf_token()
state=call("/api/state")
expect(state["settings"]["portal_setup"]["state"]=="disabled"
       and not state.get("haos_pairing_state") and not state.get("haos_transport_at_startup"),
       "f31-empty-portal-off")
expect(call("/api/portal/connection-test",{})=={"ok":True,"result":{"transport":"unavailable"}},
       "f31-empty-portal-probe-off")
if before:
    expect(state["cards"]==[] and state["publishers"]==[],"f31-empty-unseeded")
    expect(call("/api/mutate",{"action":"card.save",
           "data":{"number":"TEST-F31-NEW","name":"Fiktivt papirkort","temporary":True},
           "profile_snapshot":state["profile"]["snapshot"]}).get("ok") is True,"f31-empty-paper-save")
state=call("/api/state")
expect([card["number"] for card in state["cards"]]==["TEST-F31-NEW"],"f31-empty-paper-preserved")
"""

_PROVE_ORIGIN = """
import json
from pathlib import Path
from sys import argv
volume=Path('/data')
assert (Path('/opt/distrikt')/'source-commit.txt').read_text().strip()==argv[1]
assert not (volume/'distrikt-beta').exists() and not (volume/'ltm-deployment/peer-binding.json').exists()
assert json.loads((volume/'ltm-2.0-beta-fictional/profile.json').read_text())=={
    'profile':'ltm-2.0-beta-fictional','schema':1,'origin':'empty-normal-beta'}
"""


def run(outer, revision):
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("An exact clean-install candidate is required")
    pair = InstalledOwnedPair(outer)
    bootstrap, administrator = ("Test!" + token_urlsafe(24) + "7" for _ in range(2))
    pair.options(DESK, dict(password=bootstrap, access_host="homeassistant.local",
                            private_pc_browser=False, drift_status=False, congregation_peer_transport=False))
    pair.run("ha", "apps", "start", "local_" + SLUGS[DESK], timeout=150)
    for phase in ("fresh", "restart"):
        if phase == "restart":
            pair.restart(DESK)
        pair.await_result(DESK, _DESKTOP_HTTP_READY, _VERSIONS[DESK], seconds=45)
        pair.command(DESK, "python3", "-c", _PROVE_ORIGIN, revision)
        if any(pair.run("docker", "container", "inspect", f"{prefix}_local_{SLUGS[PORT]}",
                        check=False).returncode == 0 for prefix in ("app", "addon")):
            raise ValueError("The empty Desktop test must not install Portal")
        packet = dict(phase=phase, bootstrap=bootstrap, administrator=administrator)
        result = pair.command(DESK, "python3", "-c", _LOCAL_PAPER, "8788",
                              data=json.dumps(packet).encode(), timeout=45, check=False)
        if result.returncode:
            safe = re.findall(rb"(?m)^LTM-DESKTOP-CI f31-[a-z0-9-]+ unexpected-result$", result.stderr or b"")
            if safe:
                print(safe[-1].decode("ascii"), flush=True)
            raise RuntimeError("The clean Desktop failed its isolated local paper check")
    print("F31 exact normal Desktop installed empty, stayed off and retained one paper record after restart.", flush=True)


if __name__ == "__main__":
    run(*sys.argv[1:])
