"""Desktop administrator entry point for the paired Portal origin policy."""
from uuid import uuid4

from haos_publisher_selection import RIGHTS, _available_portal_lock, _reviewed_fictional_workspace
from portal.access_policy import require
from portal.haos_deployment import BETA_ORIGIN
from portal.haos_origin_policy import checked_intent
from portal.haos_peer_transport import configure_paired_origin


def bind_origin_admin(server):
    accounts, store = server.accounts, server.store

    def request(session, body):
        require(type(body) is dict)
        if body == {"action":"status"}:
            wire = body
        else:
            require(body.keys() == {"action","mode","generation"} and body["action"] == "configure")
            wire = {"action":"configure","intent":checked_intent({
                "mode":body["mode"],"generation":body["generation"],"operation":str(uuid4())})}

        def check():
            with accounts.authorized_session(session) as user, store.lock:
                cfg = store.require("settings","config")
                require(not user["desk_only"] and RIGHTS <= user["permissions"]
                        and cfg.get("portal_opt_in") is True
                        and cfg.get("portal_browser_origin") == BETA_ORIGIN
                        and _reviewed_fictional_workspace(store))
                return True

        # No request is sent for a disabled configuration or stale login.
        check()
        with _available_portal_lock(server.portal_probe_lock):
            result = configure_paired_origin(wire,revalidate=check)
        if type(result) is not dict:
            raise ValueError("Portal kunne ikke bekræfte adgangstilstanden. Hent status før en ny ændring.")
        return result

    server.haos_origin_admin = request
