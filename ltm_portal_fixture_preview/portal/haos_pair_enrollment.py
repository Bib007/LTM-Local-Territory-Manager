"""OS-local first enrollment for the HAOS beta. No HTTP entry point.

The caller supplies separately approved leaf fingerprints in the binding and
routes the Desktop challenge to its local signing process, not a browser or
the public Portal. Private keys remain with their respective roles.
"""
from .access_policy import require
from .haos_deployment import HAOSDeployment
from .peer_pairing import Binding, PairingRegistry, admin_message, sign_local_proof


def enroll_portal_peer(*, portal_settings, desktop_settings, registry, binding,
                       desktop_certificate, portal_certificate, approve_locally,
                       prove_on_desktop, portal_key_file):
    """Commit first enrollment on Portal, returning its exact credential ID.

    The registry already needs a locally provisioned administrator root.
    Issuance and redemption deliberately share the registry's original
    deadline. Returning an ID is not a Desktop commit, mTLS proof, or sync
    authorization. No automatic retry or reset on a partial installation.
    """
    require(type(portal_settings) is HAOSDeployment and portal_settings.role == "portal"
            and type(desktop_settings) is HAOSDeployment and desktop_settings.role == "desktop")
    portal_settings.require_match(desktop_settings)
    require(type(binding) is Binding and binding.desktop_id == desktop_settings.installation
            and isinstance(registry, PairingRegistry) and callable(approve_locally)
            and callable(prove_on_desktop))

    nonce, deadline = registry.prepare_admin()
    signature = approve_locally(admin_message("pair", nonce, deadline, binding))
    certificates = dict(desktop_certificate=desktop_certificate,
                        portal_certificate=portal_certificate)
    challenge, code = registry.issue(binding, nonce=nonce, deadline=deadline,
                                     signature=signature, **certificates)
    return registry.redeem(
        challenge, code, binding, **certificates,
        desktop_proof=prove_on_desktop(challenge, code, binding),
        portal_proof=sign_local_proof(portal_key_file, challenge, code, binding))
