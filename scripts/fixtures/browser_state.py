"""Preconditions for fictional scenarios that start after product news."""
from profile_recap import acknowledge_popup, claim_popup


def returning_admin(server, token):
    """Treat the fixture as an existing visitor, without disabling any app feature."""
    with server.accounts.authorized_session(token) as user:
        _, current, _ = server.accounts.login_window(token)
        claim = claim_popup(server.profiles, user, current, current,
                            server.runtime_status.version, False, True, '0' * 32)
        if not acknowledge_popup(server.profiles, user, current, current, claim['claim']):
            raise RuntimeError('Fictional release receipt was not stored.')
