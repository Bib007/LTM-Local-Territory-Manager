"""Revision boundary for the first isolated, one-account HAOS card fixture."""
from .access_policy import require


def first_card_authorization_revision(login_revision):
    """The first live membership and the first applied D66 grant differ.

    The initial D21 account is disabled at revision 1. Its separately
    verified authorization snapshot advances it to revision 2. This
    fixture mapping is not a grant, a retry, or a later-revision adapter.
    """
    require(type(login_revision) is int and login_revision == 1)
    return 2
