"""Disposable real Desktop server; only fictional Portal readiness is stubbed."""
from contextlib import closing
import json
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"distrikt"/"app"),str(ROOT)]
from haos_publisher_selection import bind_haos_publisher_selection
from portal.haos_deployment import HAOSDeployment, BETA_ORIGIN
from server import Server
from store import Store


def stop(*args):
    raise SystemExit(0)


signal.signal(signal.SIGTERM,stop)
with TemporaryDirectory(prefix="ltm-f71-desktop-") as root:
    root=Path(root)
    deployment=root/"ltm-deployment"
    deployment.mkdir(mode=0o700)
    HAOSDeployment(str(uuid4()),"desktop",BETA_ORIGIN,"https://version.example.test").write_new(deployment)
    with closing(Store(root/"ltm-2.0-beta-fictional"/"workspace")) as store:
        with store.transaction():
            prefs=store.require("settings","config")
            store.put("settings",dict(prefs,portal_opt_in=True,portal_browser_origin=BETA_ORIGIN,
                                      external_data_enabled=False))
        store.mutate("setup.onboarding.save",{"answers":{"mode":"desk","boundary":"later",
                     "cards":"numbers","ib":"later"},"tour_completed":True})
        group_ids={}
        for group,months in (("TEST-NORD",2),("TEST-SYD",5)):
            group_ids[group]=store.mutate("publisher.save",{"name":group+" Leder","group":group,
                                                            "group_role":"overseer"})["id"]
            store.mutate("settings.save",{"portal_group_overdue":{"group":group,"months":months}})
        server=Server(("127.0.0.1",0),store)
        server.update_checker.fetcher=lambda:[]
        server.accounts.bootstrap("Fiktiv admin","Fiktiv-password-123")
        # The real selection adapter is used, with the fixture's own app
        # directory. No remote IB or invitation handler is installed.
        server.haos_pairing_state="paired"
        server.haos_deployment_state=lambda:"configured" if HAOSDeployment.load(deployment,role="desktop") else "not_configured"
        server.haos_directory_available=lambda:True
        with patch("portal.haos_pair_setup.DESKTOP",deployment):
            bind_haos_publisher_selection(server,deployment)
            if len(set(group_ids.values()))!=2:
                raise ValueError("Missing fictional groups")
            print(json.dumps({"origin":server.origin,"groups":group_ids}),flush=True)
            try:
                server.serve_forever()
            finally:
                server.server_close()
