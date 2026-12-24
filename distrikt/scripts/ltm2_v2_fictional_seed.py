"""Prepare the exact disposable Desktop publisher used by the private V2 trial."""
import secrets

from desktop_directory import publish
from profile_accounts import ProfileAccounts


def provision_trial_invitation(store, account_id):
    """Stage an invitation in an empty account store on the synthetic D20 fixture.

    Secret redemption is a separate Portal operation, after Desktop sync.
    The bootstrapped operator password exists only in this process.
    """
    if store._desktop_outbox is None:
        raise ValueError("The guarded synthetic Desktop fixture is required")
    current = store.db.execute("SELECT COUNT(*) FROM main.d66_directory_admin").fetchone()
    if tuple(current or ()) != (0,):
        raise ValueError("The fictional trial requires a fresh Desktop directory")
    name = "TEST-D66 Directory"
    password = "Trial-operator-" + secrets.token_urlsafe(24) + "!"
    accounts = ProfileAccounts(store.root)
    accounts.bootstrap(name, password)
    operator = accounts.login(name, password, "TEST-D66")
    publish(store, accounts, operator, kind="authorization.snapshot", target_id=account_id)
    publish(store, accounts, operator, kind="account.invite", target_id=account_id)
