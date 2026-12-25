"""Exact catalog-selected protected action dispatcher; not a normal route."""
from .access_policy import require
from .haos_offer_action_successor import record_scoped_portal_intent,reserve_scoped_successor


def apply_verified_catalog_action(readers, session, evidence, *, reauthorize):
    """Select the exact verified card, not the first group card or a fallback."""
    require(callable(reauthorize))
    plan,reader = reserve_scoped_successor(session,evidence,readers=readers)
    record_scoped_portal_intent(plan,reader=reader)
    return reader._apply_committed_browser_action(session,evidence,reauthorize=reauthorize)
