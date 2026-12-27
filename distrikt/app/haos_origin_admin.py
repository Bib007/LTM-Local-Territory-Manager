"""Desktop administrator entry point for the paired Portal origin policy."""
from uuid import uuid4

from haos_publisher_selection import RIGHTS, _available_portal_lock, _reviewed_fictional_workspace
from portal.access_policy import require
from portal.haos_deployment import BETA_ORIGIN
from portal.haos_origin_policy import ADOPTION_STATUS, checked_intent
from portal.haos_peer_transport import configure_paired_origin


def bind_origin_admin(server):
    accounts, store = server.accounts, server.store

    def request(session, body):
        require(type(body) is dict)
        if body == {"action":"status"}:
            wire = body
        else:
            fields = {"action","mode","generation"}
            require(body.keys() in (fields, fields | {"adopt_local"}) and body["action"] == "configure")
            intent = {"mode":body["mode"],"generation":body["generation"],"operation":str(uuid4())}
            if "adopt_local" in body:
                intent["adopt_local"] = body["adopt_local"]
            wire = {"action":"configure","intent":checked_intent(intent)}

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
            if wire == {"action":"status"}:
                result = configure_paired_origin(dict(ADOPTION_STATUS),revalidate=check)
                if type(result) is not dict:
                    # An older Portal cannot answer the optional status. A
                    # read can fall back; a configure request is never replayed.
                    check()
                    result = configure_paired_origin(wire,revalidate=check)
            else:
                result = configure_paired_origin(wire,revalidate=check)
        if type(result) is not dict:
            raise ValueError("Portal kunne ikke bekræfte adgangstilstanden. Hent status før en ny ændring.")
        return result

    server.haos_origin_admin = request
